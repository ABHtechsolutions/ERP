import base64
import binascii
import hashlib
import json
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator
from sqlalchemy import Connection, text

from app.modules.assignments import MAX_UPLOAD_BYTES, validate_pdf

ENCODED_LIMIT = ((MAX_UPLOAD_BYTES + 2) // 3) * 4
REQUEST_LIMIT = ENCODED_LIMIT + 10000
FIELDS = "id, starts_on, ends_on, reason, proof_filename, status, submitted_at, reviewed_at, review_note"


class LeaveProof(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=5, max_length=180)
    data: str = Field(min_length=1, max_length=ENCODED_LIMIT)


class LeaveSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    submission_key: UUID
    starts_on: date
    ends_on: date
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    proof: LeaveProof | None = None

    @model_validator(mode="after")
    def dates_in_order(self):
        if self.ends_on < self.starts_on:
            raise ValueError("End date must be on or after the start date.")
        return self


class LeaveRequest(BaseModel):
    id: UUID
    starts_on: date
    ends_on: date
    reason: str
    proof_filename: str | None
    status: Literal["pending", "approved", "rejected"]
    submitted_at: datetime
    reviewed_at: datetime | None
    review_note: str | None


async def read_submission(request: Request) -> tuple[LeaveSubmission, bytes | None]:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > REQUEST_LIMIT:
            raise HTTPException(413, "The PDF proof must be 5 MB or smaller.")
        body.extend(chunk)
    try:
        submission = LeaveSubmission.model_validate_json(body)
    except ValidationError as error:
        raise HTTPException(422, [{"loc": ["body", *item["loc"]], "msg": item["msg"]}
                                  for item in error.errors(include_input=False)]) from None
    if submission.proof is None:
        return submission, None
    try:
        data = base64.b64decode(submission.proof.data, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(422, "The PDF proof could not be decoded.") from None
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "The PDF proof must be 5 MB or smaller.")
    validate_pdf(submission.proof.filename, data)
    return submission, data


def list_requests(connection: Connection, limit: int, offset: int) -> list[LeaveRequest]:
    rows = connection.execute(text(f"""
        SELECT {FIELDS} FROM portal.leave_requests
        ORDER BY submitted_at DESC, id DESC LIMIT :limit OFFSET :offset
    """), {"limit": limit, "offset": offset}).mappings()
    return [LeaveRequest(**row) for row in rows]


def detail(connection: Connection, request_id: UUID) -> LeaveRequest:
    row = connection.execute(text(f"SELECT {FIELDS} FROM portal.leave_requests WHERE id = :id"), {
        "id": request_id,
    }).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Leave request not found")
    return LeaveRequest(**row)


def submit(
    connection: Connection, institution_id: UUID, user_id: UUID, submission: LeaveSubmission, data: bytes | None,
) -> LeaveRequest:
    values = submission.model_dump(exclude={"proof", "submission_key"}, mode="json")
    filename = submission.proof.filename if submission.proof else None
    metadata = json.dumps({**values, "proof_filename": filename}, sort_keys=True).encode()
    digest = hashlib.sha256(metadata + b"\0" + (data or b"")).digest()
    params = {
        "institution_id": institution_id, "user_id": user_id, "starts_on": submission.starts_on,
        "ends_on": submission.ends_on, "reason": submission.reason, "proof_filename": filename,
        "proof_data": data, "submission_key": submission.submission_key, "submission_digest": digest,
    }
    row = connection.execute(text(f"""
        INSERT INTO portal.leave_requests (institution_id, user_id, starts_on, ends_on, reason,
            proof_filename, proof_data, submission_key, submission_digest)
        VALUES (:institution_id, :user_id, :starts_on, :ends_on, :reason,
            :proof_filename, :proof_data, :submission_key, :submission_digest)
        ON CONFLICT (institution_id, user_id, submission_key) DO NOTHING
        RETURNING {FIELDS}
    """), params).mappings().one_or_none()
    if row is not None:
        return LeaveRequest(**row)
    found = connection.execute(text(f"""
        SELECT {FIELDS}, submission_digest FROM portal.leave_requests
        WHERE institution_id = :institution_id AND user_id = :user_id AND submission_key = :submission_key
    """), params).mappings().one()
    if found["submission_digest"] != digest:
        raise HTTPException(409, "This submission reference is already in use.")
    return LeaveRequest(**found)
