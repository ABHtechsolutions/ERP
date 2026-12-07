from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import Connection, text

from app.core.pdf import text_pdf
from app.modules.students import StudentProfile


class Exam(BaseModel):
    id: UUID
    title: str
    starts_at: datetime
    ends_at: datetime
    room: str | None
    status: Literal["scheduled", "cancelled", "rescheduled"]
    eligibility: Literal["pending", "eligible", "ineligible"]
    hall_ticket_available: bool


class Result(BaseModel):
    id: UUID
    semester: str
    version: int
    gpa_scale: float
    sgpa: float | None
    cgpa: float | None
    promotion_status: str | None
    published_at: datetime


class ResultLine(BaseModel):
    offering_id: UUID
    course_code: str
    course_title: str
    internal_marks: float | None
    external_marks: float | None
    total_marks: float | None
    grade: str | None


class ResultDetail(Result):
    courses: list[ResultLine]


RESULT_QUERY = """
    SELECT r.id, s.label AS semester, r.version, r.gpa_scale, r.sgpa, r.cgpa, r.promotion_status, r.published_at
    FROM portal.term_results r
    JOIN portal.semesters s ON (s.institution_id, s.id) = (r.institution_id, r.semester_id)
"""


def exams(connection: Connection, limit: int, offset: int, *, upcoming: bool = False) -> list[Exam]:
    rows = connection.execute(text("""
        SELECT e.id, e.title, e.starts_at, e.ends_at, e.room, e.status, r.eligibility,
               EXISTS (
                   SELECT 1 FROM portal.hall_tickets h
                   WHERE (h.institution_id, h.offering_id, h.exam_id, h.user_id) =
                         (r.institution_id, r.offering_id, r.exam_id, r.user_id)
               ) AS hall_ticket_available
        FROM portal.exam_sessions e
        JOIN portal.exam_registrations r
            ON (r.institution_id, r.offering_id, r.exam_id) = (e.institution_id, e.offering_id, e.id)
        WHERE NOT :upcoming OR (e.starts_at >= statement_timestamp() AND e.status <> 'cancelled')
        ORDER BY CASE WHEN :upcoming THEN e.starts_at END ASC, e.starts_at DESC, e.id DESC
        LIMIT :limit OFFSET :offset
    """), {"limit": limit, "offset": offset, "upcoming": upcoming}).mappings()
    return [Exam(**row) for row in rows]


def hall_ticket(connection: Connection, exam_id: UUID) -> bytes:
    pdf = connection.execute(text("""
        SELECT pdf FROM portal.hall_tickets WHERE exam_id = :exam_id
    """), {"exam_id": exam_id}).scalar_one_or_none()
    if pdf is None:
        raise HTTPException(404, "Hall ticket not available", headers={"Cache-Control": "no-store"})
    return pdf


def results(connection: Connection, limit: int, offset: int) -> list[Result]:
    rows = connection.execute(text(RESULT_QUERY + """
        WHERE NOT EXISTS (
            SELECT 1 FROM portal.term_results newer
            WHERE (newer.institution_id, newer.user_id, newer.semester_id) =
                  (r.institution_id, r.user_id, r.semester_id) AND newer.version > r.version
        )
        ORDER BY r.published_at DESC, r.id DESC LIMIT :limit OFFSET :offset
    """), {"limit": limit, "offset": offset}).mappings()
    return [Result(**row) for row in rows]


def result_detail(connection: Connection, result_id: UUID) -> ResultDetail:
    row = connection.execute(text(RESULT_QUERY + " WHERE r.id = :id"), {"id": result_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Published result not found")
    courses = connection.execute(text("""
        SELECT offering_id, course_code, course_title, internal_marks, external_marks, total_marks, grade
        FROM portal.term_result_lines WHERE result_id = :id
        ORDER BY course_code, offering_id
    """), {"id": result_id}).mappings()
    return ResultDetail(**row, courses=[ResultLine(**line) for line in courses])


def result_pdf(profile: StudentProfile, published_results: list[ResultDetail], *, transcript: bool) -> bytes:
    title = "Academic Transcript" if transcript else "Semester Marksheet"
    lines = [profile.institution, title, f"{profile.name} | Roll number: {profile.roll_number}", profile.program, ""]

    def display(value: float | str | None) -> str:
        if value is None:
            return "-"
        return f"{value:g}" if isinstance(value, float) else value

    for result in published_results:
        lines.extend([
            f"{result.semester} | Published {result.published_at:%d %b %Y} | Revision {result.version}",
            f"SGPA {display(result.sgpa)} | CGPA {display(result.cgpa)} | Scale {display(result.gpa_scale)}",
        ])
        if result.promotion_status:
            lines.append(result.promotion_status)
        for course in result.courses:
            lines.extend([f"{course.course_code} - {course.course_title}",
                          f"Internal {display(course.internal_marks)} | External {display(course.external_marks)} | "
                          f"Total {display(course.total_marks)} | Grade {display(course.grade)}"])
        if not result.courses:
            lines.append("No course marks published.")
        lines.append("")
    lines.append("Generated from published records. Contact the institution for a certified copy.")
    return text_pdf(lines)


def transcript_results(connection: Connection) -> list[ResultDetail]:
    # Each term can have several published revisions. Include only its latest.
    rows = connection.execute(text(RESULT_QUERY + """
        WHERE NOT EXISTS (
            SELECT 1 FROM portal.term_results newer
            WHERE (newer.institution_id, newer.user_id, newer.semester_id) =
                  (r.institution_id, r.user_id, r.semester_id) AND newer.version > r.version
        )
        ORDER BY r.published_at, r.id
    """)).mappings()
    selected = list(rows)
    if not selected:
        raise HTTPException(404, "No published results for your transcript", headers={"Cache-Control": "no-store"})
    courses = connection.execute(text("""
        SELECT result_id, offering_id, course_code, course_title, internal_marks, external_marks, total_marks, grade
        FROM portal.term_result_lines WHERE result_id = ANY(CAST(:ids AS uuid[]))
        ORDER BY course_code, offering_id
    """), {"ids": [row.id for row in selected]}).mappings()
    grouped: dict[UUID, list[ResultLine]] = {}
    for course in courses:
        grouped.setdefault(course.result_id, []).append(ResultLine(**course))
    return [ResultDetail(**row, courses=grouped.get(row.id, [])) for row in selected]
