import json
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import Connection, text


class LeaveDecision(BaseModel):
    status: Literal["approved", "rejected"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class LeaveReview(BaseModel):
    id: UUID
    student: str
    starts_on: date
    ends_on: date
    reason: str
    proof_filename: str | None


class TicketCandidate(BaseModel):
    exam_id: UUID
    user_id: UUID
    title: str
    starts_at: datetime
    roll_number: str
    student: str


def permissions(connection: Connection) -> list[str]:
    return list(connection.scalars(text("""
        SELECT permission FROM portal.student_service_staff
        UNION SELECT 'assignment_review' WHERE EXISTS (SELECT 1 FROM portal.assignment_reviewers)
        ORDER BY 1
    """)))


def leave_queue(connection: Connection) -> list[LeaveReview]:
    return [LeaveReview(**row) for row in connection.execute(text("SELECT * FROM portal.leave_review_queue()")).mappings()]


def decide_leave(connection: Connection, request_id: UUID, decision: LeaveDecision) -> None:
    outcome = connection.scalar(text("SELECT portal.review_leave(:id, :status, :note)"),
                                {"id": request_id, **decision.model_dump()})
    if outcome == "missing":
        raise HTTPException(404, "Leave request not available for review")
    if outcome == "closed":
        raise HTTPException(409, "This leave request already has a decision")
    if outcome != "ok":
        raise HTTPException(422, "A decision and reason are required")


def leave_proof(connection: Connection, request_id: UUID) -> bytes:
    pdf = connection.scalar(text("SELECT portal.audit_legacy_proof(:id,'leave_proof')"), {"id": request_id})
    if pdf is None:
        raise HTTPException(404, "Proof not available")
    return pdf


def ticket_queue(connection: Connection) -> list[TicketCandidate]:
    return [TicketCandidate(**row) for row in connection.execute(text("SELECT * FROM portal.eligible_ticket_queue()")).mappings()]


def issue_ticket(connection: Connection, exam_id: UUID, user_id: UUID, data: bytearray) -> None:
    outcome = connection.scalar(text("SELECT portal.issue_hall_ticket(:exam, :student, :pdf)"),
                                {"exam": exam_id, "student": user_id, "pdf": data})
    if outcome == "missing":
        raise HTTPException(404, "The exam or eligible student is unavailable for issuance")
    if outcome != "ok":
        raise HTTPException(409, "A ticket already exists for this exam and student")


class RevaluationRequest(BaseModel):
    offering_id: UUID
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class RevaluationDecision(BaseModel):
    approve: bool
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class CorrectedResult(BaseModel):
    internal_marks: Decimal = Field(ge=0, max_digits=7, decimal_places=2)
    external_marks: Decimal = Field(ge=0, max_digits=7, decimal_places=2)
    grade: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
    sgpa: Decimal = Field(ge=0, max_digits=5, decimal_places=2)
    cgpa: Decimal = Field(ge=0, max_digits=5, decimal_places=2)
    promotion_status: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class RevaluationProposal(BaseModel):
    correction: CorrectedResult | None = None
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


REVALUATION_FIELDS = "id, offering_id, reason, status, submitted_at, decision_note, corrected_result_id"


def revaluations(connection: Connection, result_id: UUID) -> list[dict]:
    return [dict(row) for row in connection.execute(text(f"""
        SELECT {REVALUATION_FIELDS} FROM portal.revaluations WHERE result_id = :id ORDER BY submitted_at, id
    """), {"id": result_id}).mappings()]


def request_revaluation(connection: Connection, result_id: UUID, data: RevaluationRequest) -> dict:
    values = {"id": result_id, **data.model_dump()}
    course = connection.execute(text("""
        SELECT l.institution_id, l.user_id FROM portal.term_result_lines l
        JOIN portal.term_results r ON (r.institution_id, r.id) = (l.institution_id, l.result_id)
        WHERE l.result_id = :id AND l.offering_id = :offering_id
          AND NOT EXISTS (SELECT 1 FROM portal.term_results newer
              WHERE (newer.institution_id, newer.user_id, newer.semester_id) = (r.institution_id, r.user_id, r.semester_id)
                AND newer.version > r.version)
    """), values).one_or_none()
    if course is None:
        raise HTTPException(404, "Current published course result not found")
    row = connection.execute(text(f"""
        INSERT INTO portal.revaluations (institution_id,user_id,result_id,offering_id,reason)
        VALUES (:tenant,:user,:id,:offering_id,:reason)
        ON CONFLICT (institution_id,user_id,result_id,offering_id) DO NOTHING
        RETURNING {REVALUATION_FIELDS}
    """), {**values, "tenant": course.institution_id, "user": course.user_id}).mappings().one_or_none()
    if row is None:
        row = connection.execute(text(f"""
            SELECT {REVALUATION_FIELDS} FROM portal.revaluations WHERE result_id = :id AND offering_id = :offering_id
        """), values).mappings().one()
        if row.reason != data.reason:
            raise HTTPException(409, "A revaluation has already been requested for this course result")
    return dict(row)


def revaluation_queue(connection: Connection) -> list[dict]:
    return [dict(row) for row in connection.execute(text("SELECT * FROM portal.revaluation_queue()")).mappings()]


def propose_revaluation(connection: Connection, request_id: UUID, body: RevaluationProposal) -> None:
    correction = json.dumps(body.correction.model_dump(mode="json")) if body.correction else None
    outcome = connection.scalar(text("SELECT portal.propose_revaluation(:id, CAST(:correction AS jsonb), :note)"),
                                {"id": request_id, "correction": correction, "note": body.note})
    check_revaluation_outcome(outcome)


def decide_revaluation(connection: Connection, request_id: UUID, body: RevaluationDecision) -> None:
    outcome = connection.scalar(text("SELECT portal.decide_revaluation(:id,:approve,:note)"),
                                {"id": request_id, **body.model_dump()})
    check_revaluation_outcome(outcome)


def check_revaluation_outcome(outcome: str) -> None:
    if outcome == "ok":
        return
    errors = {"missing": (404, "Request not available for this reviewer"),
              "closed": (409, "The request is no longer open for this action"),
              "stale": (409, "A newer result exists. Use the current published result."),
              "invalid": (422, "Approval requires a correction within the result grading scale.")}
    raise HTTPException(*errors[outcome])


class AttendanceCorrection(BaseModel):
    operation_id: UUID
    status: Literal["present", "absent", "late", "excused"]
    credit: Decimal | None = Field(ge=0, le=1, decimal_places=4)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


def attendance_review_queue(connection: Connection) -> list[dict]:
    return [dict(row) for row in connection.execute(text("SELECT * FROM portal.attendance_review_queue()")).mappings()]


def correct_attendance(connection: Connection, session_id: UUID, student_id: UUID, body: AttendanceCorrection) -> None:
    outcome = connection.scalar(text("""
        SELECT portal.correct_attendance(:operation_id, :session, :student, :status, :credit, :reason)
    """), {"session": session_id, "student": student_id, **body.model_dump()})
    if outcome == "missing":
        raise HTTPException(404, "Published mark not available for correction")
    if outcome != "ok":
        raise HTTPException(409, "The correction reference has already been used")


class AnnouncementInput(BaseModel):
    id: UUID
    offering_id: UUID | None = None
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


def announcements(connection: Connection, limit: int = 50, announcement_id: UUID | None = None) -> list[dict]:
    return [dict(row) for row in connection.execute(text("""
        SELECT id,title,body,published_at, EXISTS(SELECT 1 FROM portal.notice_attachments n
          WHERE (n.institution_id,n.notice_id)=(a.institution_id,a.id)) AS has_attachment
        FROM portal.student_announcements a
        WHERE CAST(:announcement_id AS uuid) IS NULL OR id = :announcement_id
        ORDER BY published_at DESC,id LIMIT :limit
    """), {"limit": limit, "announcement_id": announcement_id}).mappings()]


def author_announcement(connection: Connection, body: AnnouncementInput) -> None:
    outcome = connection.scalar(text("SELECT portal.create_student_announcement(:id,:offering_id,:title,:body)"),
                                body.model_dump())
    check_revaluation_outcome(outcome if outcome != "conflict" else "closed")


def staff_announcements(connection: Connection) -> dict:
    return {"pending": [dict(row) for row in connection.execute(text("SELECT * FROM portal.pending_student_announcements()")).mappings()],
            "courses": [dict(row) for row in connection.execute(text("SELECT * FROM portal.announcement_courses()")).mappings()]}


def decide_announcement(connection: Connection, announcement_id: UUID, body: RevaluationDecision) -> None:
    outcome = connection.scalar(text("SELECT portal.decide_student_announcement(:id,:approve,:note)"),
                                {"id": announcement_id, **body.model_dump()})
    if outcome == "missing":
        raise HTTPException(404, "Announcement not available for approval")
    if outcome != "ok":
        raise HTTPException(409, "Announcement already decided")
