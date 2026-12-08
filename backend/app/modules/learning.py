from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import Connection, text


class CourseSummary(BaseModel):
    id: UUID
    code: str
    title: str
    term: str
    term_id: UUID
    elective: bool
    completed: int
    total: int


class Material(BaseModel):
    id: UUID
    filename: str


class LessonSummary(BaseModel):
    id: UUID
    unit: str
    title: str
    completed: bool
    materials: list[Material]


class CourseDetail(CourseSummary):
    syllabus: str
    lessons: list[LessonSummary]


class LessonDetail(BaseModel):
    id: UUID
    title: str
    body: str
    completed: bool
    materials: list[Material]
    media_type: str | None
    media_url: str | None
    next_lesson_id: UUID | None


def courses(connection: Connection) -> list[CourseSummary]:
    rows = connection.execute(text("""
        SELECT o.id, c.code, c.title, s.label AS term, s.id AS term_id, o.elective,
               count(p.lesson_id) AS completed, count(l.id) AS total
        FROM portal.enrollments e
        JOIN portal.course_offerings o ON (o.institution_id, o.id) = (e.institution_id, e.offering_id)
        JOIN portal.courses c ON (c.institution_id, c.id) = (o.institution_id, o.course_id)
        JOIN portal.semesters s ON (s.institution_id, s.id) = (o.institution_id, o.semester_id)
        LEFT JOIN portal.lessons l ON (l.institution_id, l.course_id) = (c.institution_id, c.id)
        LEFT JOIN portal.lesson_progress p
          ON (p.institution_id, p.enrollment_id, p.lesson_id) = (e.institution_id, e.id, l.id)
        GROUP BY o.id, s.id, s.label, c.code, c.title, o.elective ORDER BY c.code, s.label, o.id
    """)).mappings()
    return [CourseSummary.model_validate(dict(row)) for row in rows]


def require_course(connection: Connection, offering_id: UUID) -> None:
    if not connection.scalar(text("SELECT EXISTS (SELECT 1 FROM portal.course_offerings WHERE id = :id)"),
                             {"id": offering_id}):
        raise HTTPException(404, "Course not found")


def course(connection: Connection, offering_id: UUID) -> CourseDetail:
    summary = next((item for item in courses(connection) if item.id == offering_id), None)
    if summary is None:
        raise HTTPException(404, "Course not found")
    syllabus = connection.execute(text("""
        SELECT c.syllabus FROM portal.course_offerings o JOIN portal.courses c
          ON (c.institution_id, c.id) = (o.institution_id, o.course_id)
        WHERE o.id = :offering_id
    """), {"offering_id": offering_id}).scalar_one()
    rows = connection.execute(text("""
        SELECT l.id, l.title, u.title AS unit, p.lesson_id IS NOT NULL AS completed,
            COALESCE((
                SELECT jsonb_agg(jsonb_build_object('id', m.id, 'filename', m.filename) ORDER BY m.filename, m.id)
                FROM portal.materials m
                WHERE (m.institution_id, m.lesson_id) = (l.institution_id, l.id)
            ), '[]'::jsonb) AS materials
        FROM portal.enrollments e
        JOIN portal.units u ON (u.institution_id, u.course_id) = (e.institution_id, e.course_id)
        JOIN portal.lessons l ON (l.institution_id, l.unit_id) = (u.institution_id, u.id)
        LEFT JOIN portal.lesson_progress p
          ON (p.institution_id, p.enrollment_id, p.lesson_id) = (e.institution_id, e.id, l.id)
        WHERE e.offering_id = :offering_id
        ORDER BY u.position, l.position
    """), {"offering_id": offering_id}).mappings()
    return CourseDetail(**summary.model_dump(), syllabus=syllabus,
                        lessons=[LessonSummary.model_validate(dict(row)) for row in rows])


def lookup_lesson(connection: Connection, offering_id: UUID, lesson_id: UUID):
    row = connection.execute(text("""
        SELECT e.institution_id, e.id AS enrollment_id, l.id, l.course_id, l.title, l.body, l.media_type, l.media_url,
               p.lesson_id IS NOT NULL AS completed
        FROM portal.enrollments e
        JOIN portal.course_offerings o ON (o.institution_id, o.id) = (e.institution_id, e.offering_id)
        JOIN portal.lessons l ON (l.institution_id, l.course_id) = (o.institution_id, o.course_id)
        LEFT JOIN portal.lesson_progress p
          ON (p.institution_id, p.enrollment_id, p.lesson_id) = (e.institution_id, e.id, l.id)
        WHERE o.id = :offering_id AND l.id = :lesson_id
    """), {"offering_id": offering_id, "lesson_id": lesson_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Lesson not found")
    return row


def lesson(connection: Connection, offering_id: UUID, lesson_id: UUID) -> LessonDetail:
    row = lookup_lesson(connection, offering_id, lesson_id)
    next_lesson_id = connection.scalar(text("""
        SELECT next_id FROM (
            SELECT l.id, lead(l.id) OVER (ORDER BY u.position, l.position, l.id) AS next_id
            FROM portal.lessons l JOIN portal.units u ON (u.institution_id,u.id) = (l.institution_id,l.unit_id)
            WHERE l.institution_id = :institution_id AND l.course_id = :course_id
        ) AS ordered WHERE id = :id
    """), dict(row))
    notes = connection.execute(text("""
        SELECT id, filename FROM portal.materials WHERE lesson_id = :lesson_id ORDER BY filename
    """), {"lesson_id": lesson_id}).mappings()
    return LessonDetail.model_validate({**row, "materials": [dict(item) for item in notes], "next_lesson_id": next_lesson_id})


def complete(connection: Connection, offering_id: UUID, lesson_id: UUID) -> LessonDetail:
    row = lookup_lesson(connection, offering_id, lesson_id)
    connection.execute(text("""
        INSERT INTO portal.lesson_progress (institution_id, enrollment_id, course_id, lesson_id)
        VALUES (:institution_id, :enrollment_id, :course_id, :id)
        ON CONFLICT (institution_id, enrollment_id, lesson_id) DO NOTHING
    """), dict(row))
    return lesson(connection, offering_id, lesson_id)


def material(connection: Connection, offering_id: UUID, lesson_id: UUID, material_id: UUID):
    lookup_lesson(connection, offering_id, lesson_id)
    row = connection.execute(text("""
        SELECT filename, content FROM portal.materials WHERE lesson_id = :lesson_id AND id = :material_id
    """), {"lesson_id": lesson_id, "material_id": material_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Material not found")
    return row
