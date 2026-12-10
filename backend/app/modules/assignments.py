from base64 import b64decode
from binascii import Error as Base64Error
from io import BytesIO
from zipfile import BadZipFile, ZipFile
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import AwareDatetime, BaseModel, Field, ValidationError
from sqlalchemy import Connection, text

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ENCODED_SIZE = ((MAX_UPLOAD_BYTES + 2) // 3) * 4


class Receipt(BaseModel):
    receipt_id: UUID
    filename: str
    submitted_at: datetime
    attempt_number: int
    comment: str


class Draft(BaseModel):
    filename: str | None
    comment: str
    updated_at: datetime


class Attachment(BaseModel):
    filename: str = Field(min_length=5, max_length=180)
    data: str = Field(max_length=MAX_ENCODED_SIZE, repr=False)


class SubmissionInput(BaseModel):
    comment: str = Field(default="", max_length=2000)
    attachment: Attachment | None = None


class ReviewInput(BaseModel):
    state: Literal["Under review", "Graded", "Resubmit"]
    score: int | None = Field(default=None, ge=0)
    feedback: str = Field(default="", max_length=2000)
    resubmit_until: AwareDatetime | None = None


class Assignment(BaseModel):
    id: UUID
    title: str
    instructions: str
    offering_id: UUID
    course_code: str
    course_title: str
    due_at: datetime
    maximum_marks: int | None
    status: Literal["Pending", "Draft saved", "Submitted", "Under review", "Graded", "Resubmit", "Overdue"]
    can_submit: bool
    submission: Receipt | None
    file_types: list[str]
    attempt_limit: int | None
    late_until: datetime | None
    score: int | None
    feedback: str | None
    resubmit_until: datetime | None


class AssignmentDetail(Assignment):
    previous_submissions: list[Receipt]
    draft: Draft | None


class UpcomingAssignment(BaseModel):
    id: UUID
    title: str
    course_title: str
    due_at: datetime


def upcoming(connection: Connection) -> list[UpcomingAssignment]:
    rows = connection.execute(text("""
        SELECT a.id, a.title, c.title AS course_title, a.due_at
        FROM portal.assignments a
        JOIN portal.course_offerings o ON (o.institution_id, o.id) = (a.institution_id, a.offering_id)
        JOIN portal.courses c ON (c.institution_id, c.id) = (o.institution_id, o.course_id)
        WHERE a.due_at >= statement_timestamp() AND NOT EXISTS (
            SELECT 1 FROM portal.assignment_submissions s
            WHERE (s.institution_id, s.offering_id, s.assignment_id) = (a.institution_id, a.offering_id, a.id)
        )
        ORDER BY a.due_at, a.id
        LIMIT 5
    """)).mappings()
    return [UpcomingAssignment(**row) for row in rows]


def list_assignments(connection: Connection, assignment_id: UUID | None = None, *,
                     offering_id: UUID | None = None) -> list[Assignment]:
    rows = connection.execute(text("""
        SELECT a.id, a.offering_id, a.title, a.instructions, c.code AS course_code, c.title AS course_title, a.due_at,
               a.maximum_marks, a.file_types, a.attempt_limit, a.late_until, CASE WHEN r.state = 'Graded' THEN r.score END AS score, CASE WHEN r.state <> 'Under review' THEN r.feedback END AS feedback, r.resubmit_until,
               COALESCE(r.state, CASE WHEN s.submitted_at IS NOT NULL THEN 'Submitted'
                    WHEN coalesce(a.late_until,a.due_at) < statement_timestamp() THEN 'Overdue'
                    WHEN d.updated_at IS NOT NULL THEN 'Draft saved' ELSE 'Pending' END) AS status,
               portal.assignment_open(a.id, a.due_at) AS can_submit,
               s.receipt_id, s.filename, s.submitted_at, s.attempt_number, s.comment
        FROM portal.assignments a
        JOIN portal.course_offerings o ON (o.institution_id, o.id) = (a.institution_id, a.offering_id)
        JOIN portal.courses c ON (c.institution_id, c.id) = (o.institution_id, o.course_id)
        LEFT JOIN LATERAL (
            SELECT receipt_id, filename, submitted_at, attempt_number, comment
            FROM portal.assignment_submissions
            WHERE (institution_id, offering_id, assignment_id) = (a.institution_id, a.offering_id, a.id)
            ORDER BY attempt_number DESC
            LIMIT 1
        ) s ON true
        LEFT JOIN LATERAL (
            SELECT state, score, feedback, resubmit_until FROM portal.assignment_reviews
            WHERE institution_id = a.institution_id AND receipt_id = s.receipt_id
            ORDER BY id DESC LIMIT 1
        ) r ON true
        LEFT JOIN portal.assignment_drafts d
          ON (d.institution_id, d.offering_id, d.assignment_id) = (a.institution_id, a.offering_id, a.id)
        WHERE (CAST(:assignment_id AS uuid) IS NULL OR a.id = :assignment_id)
          AND (CAST(:offering_id AS uuid) IS NULL OR a.offering_id = :offering_id)
        ORDER BY a.due_at, a.id
    """), {"assignment_id": assignment_id, "offering_id": offering_id}).mappings()
    return [
        Assignment(**row, submission=Receipt(**row) if row["submitted_at"] is not None else None)
        for row in rows
    ]


def detail(connection: Connection, assignment_id: UUID) -> AssignmentDetail:
    items = list_assignments(connection, assignment_id)
    if not items:
        raise HTTPException(404, "Assignment not found")
    assignment = items[0]
    previous = []
    if assignment.submission and assignment.submission.attempt_number > 1:
        rows = connection.execute(text("""
            SELECT receipt_id, filename, submitted_at, attempt_number, comment
            FROM portal.assignment_submissions
            WHERE assignment_id = :assignment_id AND attempt_number < :latest
            ORDER BY attempt_number DESC
        """), {"assignment_id": assignment_id, "latest": assignment.submission.attempt_number}).mappings()
        previous = [Receipt(**row) for row in rows]
    draft = connection.execute(text("""
        SELECT filename, comment, updated_at FROM portal.assignment_drafts WHERE assignment_id = :id
    """), {"id": assignment_id}).mappings().one_or_none()
    return AssignmentDetail(**assignment.model_dump(), previous_submissions=previous,
                            draft=Draft(**draft) if draft is not None else None)


async def read_upload(request: Request, filename: str) -> bytearray:
    validate_pdf_filename(filename)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "The PDF must be 5 MB or smaller.")
        data.extend(chunk)
    validate_pdf_bytes(data)
    return data


def validate_pdf_filename(filename: str) -> None:
    if not filename.lower().endswith(".pdf") or any(
        char in "/\\" or not char.isprintable() for char in filename
    ):
        raise HTTPException(422, "Choose a PDF file with a valid filename.")


def validate_pdf_bytes(data: bytes | bytearray) -> None:
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise HTTPException(422, "Choose a valid PDF file.")


def validate_pdf(filename: str, data: bytes | bytearray) -> None:
    validate_pdf_filename(filename)
    validate_pdf_bytes(data)


async def read_input(request: Request) -> tuple[SubmissionInput, bytes | None]:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_ENCODED_SIZE + 16000:
            raise HTTPException(413, "The assignment file must be 5 MB or smaller.")
        body.extend(chunk)
    try:
        payload = SubmissionInput.model_validate_json(body)
        data = b64decode(payload.attachment.data, validate=True) if payload.attachment else None
    except (ValidationError, Base64Error, ValueError):
        raise HTTPException(422, "Invalid comments or attachment.") from None
    if data is not None:
        validate_attachment(payload.attachment.filename, data)
    return payload, data


def validate_attachment(filename: str, data: bytes) -> None:
    kind = filename.rpartition(".")[2].lower()
    if kind not in {"pdf", "docx", "zip"} or any(
        char in "/\\" or not char.isprintable() for char in filename
    ):
        raise HTTPException(422, "Choose a PDF, DOCX, or ZIP with a valid filename.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "The assignment file must be 5 MB or smaller.")
    if kind == "pdf":
        validate_pdf(filename, data)
        return
    try:
        with ZipFile(BytesIO(data)) as archive:
            names = archive.namelist()
            if not names or (kind == "docx" and not {"[Content_Types].xml", "word/document.xml"}.issubset(names)):
                raise BadZipFile
    except (BadZipFile, ValueError, OSError):
        raise HTTPException(422, f"Choose a valid {kind.upper()} file.") from None


def lock_assignment(connection: Connection, assignment_id: UUID, user_id: UUID) -> Assignment:
    key = f"assignment:{assignment_id}:student:{user_id}"
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key})
    items = list_assignments(connection, assignment_id)
    if not items:
        raise HTTPException(404, "Assignment not found")
    return items[0]


def check_type(assignment: Assignment, filename: str) -> None:
    if filename.rpartition(".")[2].lower() not in assignment.file_types:
        raise HTTPException(422, "This assignment accepts " + ", ".join(kind.upper() for kind in assignment.file_types) + ".")


def save_draft(connection: Connection, assignment_id: UUID, user_id: UUID, body: SubmissionInput,
               data: bytes | None) -> Draft:
    assignment = lock_assignment(connection, assignment_id, user_id)
    if not assignment.can_submit:
        raise HTTPException(409, "This assignment is closed for submissions.")
    filename = body.attachment.filename if body.attachment else None
    if filename is not None:
        check_type(assignment, filename)
    row = connection.execute(text("""
        INSERT INTO portal.assignment_drafts (institution_id, offering_id, assignment_id, user_id, filename, file_data, comment)
        SELECT institution_id, offering_id, id, :user, :filename, :data, :comment
        FROM portal.assignments WHERE id = :id
        ON CONFLICT (institution_id, offering_id, assignment_id, user_id) DO UPDATE
           SET filename = COALESCE(EXCLUDED.filename, assignment_drafts.filename),
               file_data = COALESCE(EXCLUDED.file_data, assignment_drafts.file_data),
               comment = EXCLUDED.comment, updated_at = statement_timestamp()
        RETURNING filename, comment, updated_at
    """), {"id": assignment_id, "user": user_id, "filename": filename, "data": data,
           "comment": body.comment}).mappings().one()
    return Draft(**row)


def submit(
    connection: Connection, assignment_id: UUID, user_id: UUID, filename: str | None,
    data: bytes | bytearray | None, comment: str = ""
) -> Receipt:
    assignment = lock_assignment(connection, assignment_id, user_id)
    if filename is None:
        draft = connection.execute(text("""
            SELECT filename, file_data FROM portal.assignment_drafts WHERE assignment_id = :id
        """), {"id": assignment_id}).mappings().one_or_none()
        if draft is None and assignment.submission and assignment.submission.comment == comment and assignment.status != "Resubmit":
            return assignment.submission
        if draft is None or draft.filename is None:
            raise HTTPException(422, "Choose a file or save one in your draft before submitting.")
        filename, data = draft.filename, draft.file_data
    check_type(assignment, filename)
    params = {"assignment_id": assignment_id, "user_id": user_id, "filename": filename, "data": data,
              "comment": comment}
    # A reviewer reopening the latest attempt authorizes a new receipt even if the file is unchanged.
    if assignment.status != "Resubmit":
        identical = connection.execute(text("""
            SELECT receipt_id, filename, submitted_at, attempt_number, comment
            FROM portal.assignment_submissions
            WHERE assignment_id = :assignment_id AND user_id = :user_id
              AND filename = :filename AND file_data = :data AND comment = :comment
            ORDER BY attempt_number DESC LIMIT 1
        """), params).mappings().one_or_none()
        if identical is not None:
            return Receipt(**identical)
    if not assignment.can_submit:
        raise HTTPException(409, "This assignment is closed for submissions.")

    row = connection.execute(text("""
        INSERT INTO portal.assignment_submissions
            (institution_id, offering_id, assignment_id, user_id, filename, file_data, comment, attempt_number)
        SELECT institution_id, offering_id, id, :user_id, :filename, :data, :comment, :attempt
        FROM portal.assignments WHERE id = :assignment_id AND portal.assignment_open(id, due_at)
        RETURNING receipt_id, filename, submitted_at, attempt_number, comment
    """), {**params, "attempt": (assignment.submission.attempt_number if assignment.submission else 0) + 1}).mappings().one_or_none()
    if row is None:
        raise HTTPException(409, "This assignment is closed for submissions.")
    connection.execute(text("DELETE FROM portal.assignment_drafts WHERE assignment_id = :id"), {"id": assignment_id})
    return Receipt(**row)


def review_queue(connection: Connection) -> list[dict]:
    if not connection.scalar(text("""
        SELECT EXISTS(SELECT 1 FROM portal.staff_actor() WHERE role IN ('professor','assistant_professor'))
            OR EXISTS(SELECT 1 FROM portal.assignment_reviewers)
    """)):
        raise HTTPException(403, "Assignment reviewer access is required.")
    return [dict(row) for row in connection.execute(text("SELECT * FROM portal.review_queue()")).mappings()]


def review_file(connection: Connection, receipt_id: UUID):
    row = connection.execute(text("SELECT * FROM portal.review_file(:id)"), {"id": receipt_id}).one_or_none()
    if row is None:
        raise HTTPException(404, "Submission not available for review.")
    return row


def record_review(connection: Connection, receipt_id: UUID, body: ReviewInput) -> None:
    outcome = connection.scalar(text("""
        SELECT portal.record_assignment_review(:id, :state, :score, :feedback, :resubmit_until)
    """), {"id": receipt_id, **body.model_dump()})
    errors = {"missing": (404, "Submission not available for review."),
              "closed": (409, "This attempt already has a decision."),
              "invalid": (422, "Check the marks, feedback and revised deadline. Grading requires configured maximum marks.")}
    if outcome != "ok":
        raise HTTPException(*errors[outcome])


def student_file(connection: Connection, assignment_id: UUID, receipt_id: UUID):
    # The existing submission policy restricts both institution and Student ownership.
    row = connection.execute(text("""
        SELECT filename, file_data FROM portal.assignment_submissions
        WHERE assignment_id=:assignment AND receipt_id=:receipt
    """), {"assignment": assignment_id, "receipt": receipt_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Submission not found")
    return row
