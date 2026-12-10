"""Tenant-scoped admissions commands and one-use applicant credentials."""

import hmac
import re
import secrets
from datetime import UTC, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import Connection, text

from app.modules import auth, staff_workflows

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Token = Annotated[str, StringConstraints(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")]


class Lead(BaseModel):
    id: UUID
    program_id: UUID
    full_name: ShortText
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]
    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    counselor_id: UUID | None = None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter an email address.")
        return value.lower()


class PublicInquiry(BaseModel):
    id: UUID
    program_id: UUID
    full_name: ShortText
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return Lead.normalize_email(value)


class PublicRoute(BaseModel):
    counselor_id: UUID | None = None
    enabled: bool

    @model_validator(mode="after")
    def require_counselor(self):
        if self.enabled and self.counselor_id is None:
            raise ValueError("Choose an active admissions counselor.")
        return self


class Interview(BaseModel):
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    location: ShortText

    @model_validator(mode="after")
    def validate_duration(self):
        if not timedelta() < self.ends_at - self.starts_at <= timedelta(hours=4):
            raise ValueError("Interview duration must be between zero and four hours.")
        return self


def submit_inquiry(connection: Connection, campus: str, body: PublicInquiry, peer: str, secret: str, demo: bool) -> str:
    digest = hmac.digest(secret.encode(), ("public-admissions:" + peer).encode(), "sha256")
    return connection.scalar(text("""
        SELECT portal.submit_public_admission(:campus,:program_id,:id,:full_name,:email,:peer,:demo)
    """), {"campus": campus.lower(), "peer": digest, "demo": demo, **body.model_dump()})


class ApplicantContact(BaseModel):
    id: UUID
    method: Literal["email", "phone", "meeting"]
    details: Note


class Transition(BaseModel):
    stage: Literal["contacted", "counseled", "applied", "documents_verified", "interviewed",
                   "selected", "waitlisted", "rejected"]
    note: Note


class CounselorAssignment(BaseModel):
    counselor_id: UUID


class DocumentReview(BaseModel):
    state: Literal["verified", "rejected"]


class Offer(BaseModel):
    roll_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64,
                                                   pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]
    fee_paise: Annotated[int, Field(ge=1, le=10_000_000_000, strict=True)]


class ApplicantToken(BaseModel):
    token: Token = Field(repr=False)


class TokenGrant(ApplicantToken):
    admission_id: UUID
    expires_in: int = 48 * 60 * 60


class Claim(ApplicantToken):
    password: Annotated[str, Field(min_length=12, max_length=256, repr=False)]


class Offering(BaseModel):
    enabled: bool


def listing(connection: Connection) -> list[dict]:
    return [dict(row) for row in connection.execute(text("SELECT * FROM portal.admission_list()")).mappings()]


def programs(connection: Connection) -> list[dict]:
    return [dict(row) for row in connection.execute(text("""
        SELECT p.id,p.code,p.name FROM portal.programs p JOIN portal.staff_actor() a USING(institution_id)
        ORDER BY p.name,p.id
    """)).mappings()]


def create(connection: Connection, lead: Lead) -> None:
    staff_workflows.require_ok(connection.scalar(text("""
        SELECT portal.create_admission(:id,:program_id,:full_name,:email,:source,:counselor_id)
    """), lead.model_dump()))


def advance(connection: Connection, admission: UUID, body: Transition) -> None:
    staff_workflows.require_ok(connection.scalar(text("""
        SELECT portal.advance_admission(:id,:stage,:note)
    """), {"id": admission, **body.model_dump()}))


def assign(connection: Connection, admission: UUID, counselor: UUID) -> None:
    staff_workflows.require_ok(connection.scalar(text("""
        SELECT portal.assign_admission(:id,:counselor)
    """), {"id": admission, "counselor": counselor}))


def documents(connection: Connection, admission: UUID) -> list[dict]:
    return [dict(row) for row in connection.execute(text("""
        SELECT * FROM portal.admission_documents(:id)
    """), {"id": admission}).mappings()]


def file(connection: Connection, admission: UUID, document: UUID) -> bytes:
    data = connection.scalar(text("SELECT * FROM portal.admission_document_file(:id,:doc)"),
                             {"id": admission, "doc": document})
    if data is None:
        staff_workflows.require_ok("missing")
    return data


def add_document(connection: Connection, admission: UUID, document: UUID, kind: str, data: bytes) -> None:
    staff_workflows.require_ok(connection.scalar(text("""
        SELECT portal.add_admission_document(:id,:doc,:kind,:data)
    """), {"id": admission, "doc": document, "kind": kind, "data": data}))


def review_document(connection: Connection, admission: UUID, document: UUID, state: str) -> None:
    staff_workflows.require_ok(connection.scalar(text("""
        SELECT portal.review_admission_document(:id,:doc,:state)
    """), {"id": admission, "doc": document, "state": state}))


def offer(connection: Connection, admission: UUID, body: Offer) -> TokenGrant:
    token = secrets.token_urlsafe(32)
    staff_workflows.require_ok(connection.scalar(text("""
        SELECT portal.prepare_admission_offer(:id,:roll_number,:fee_paise,:digest)
    """), {"id": admission, "digest": auth.digest(token), **body.model_dump()}))
    return TokenGrant(admission_id=admission, token=token)


def grant_status_access(connection: Connection, admission: UUID) -> TokenGrant:
    token = secrets.token_urlsafe(32)
    staff_workflows.require_ok(connection.scalar(text("SELECT portal.grant_admission_status(:id,:digest)"),
                                                {"id": admission, "digest": auth.digest(token)}))
    return TokenGrant(admission_id=admission, token=token, expires_in=30 * 24 * 60 * 60)


def accept_offer(connection: Connection, admission: UUID, token: str) -> None:
    staff_workflows.require_ok(connection.scalar(text("""
        SELECT portal.accept_admission_offer(:id,:digest,:placeholder)
    """), {"id": admission, "digest": auth.digest(token), "placeholder": auth.DUMMY_HASH}))


def add_transfer(connection: Connection, admission: UUID, payment: UUID, data: bytes) -> None:
    staff_workflows.require_ok(connection.scalar(text("""
        SELECT portal.record_admission_transfer(:id,:payment,:data)
    """), {"id": admission, "payment": payment, "data": data}))


def enroll(connection: Connection, admission: UUID) -> TokenGrant:
    readiness = connection.execute(text("SELECT * FROM portal.admission_readiness(:target)"),
                                   {"target": admission}).mappings().one_or_none()
    if readiness is None:
        raise HTTPException(404, "Applicant unavailable")
    if not readiness["can_enroll"]:
        if readiness["claimed"]:
            raise HTTPException(409, "The Student account is already activated")
        if readiness["stage"] != "accepted":
            raise HTTPException(409, "The applicant must accept the offer before enrollment")
        if not readiness["payment_settled"]:
            raise HTTPException(409, "Finance must settle the admission invoice before enrollment")
        raise HTTPException(409, "Academic Coordination must link a published course to this program before enrollment")
    token = secrets.token_urlsafe(32)
    staff_workflows.require_ok(connection.scalar(text("""
        SELECT portal.complete_admission(:id,:digest)
    """), {"id": admission, "digest": auth.digest(token)}))
    return TokenGrant(admission_id=admission, token=token)


def claim(connection: Connection, admission: UUID, body: Claim) -> None:
    query = text("SELECT portal.claim_admission_account(:id,:digest,:hash)")
    params = {"id": admission, "digest": auth.digest(body.token), "hash": None}
    staff_workflows.require_ok(connection.scalar(query, params))
    staff_workflows.require_ok(connection.scalar(query, {**params, "hash": auth.PASSWORDS.hash(body.password)}))


def set_offering(connection: Connection, program: UUID, offering: UUID, enabled: bool) -> None:
    staff_workflows.require_ok(connection.scalar(text("""
        SELECT portal.set_admission_offering(:program,:offering,:enabled)
    """), {"program": program, "offering": offering, "enabled": enabled}))


def calendar_event(admission_id: UUID, event) -> str:
    from app.modules.academic_records import calendar_text, fold_calendar_line

    stamp = "%Y%m%dT%H%M%SZ"
    cancelled = bool(event.get("cancelled", False))
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ABH//Admissions//EN", "BEGIN:VEVENT",
        f"UID:{admission_id}@admissions.abh.local", "DTSTAMP:" + event["updated_at"].astimezone(UTC).strftime(stamp),
        "DTSTART:" + event["starts_at"].astimezone(UTC).strftime(stamp),
        "DTEND:" + event["ends_at"].astimezone(UTC).strftime(stamp),
        f"SEQUENCE:{event['sequence'] + int(cancelled)}", "SUMMARY:Admissions interview",
        "LOCATION:" + calendar_text(event["location"]),
        "STATUS:" + ("CANCELLED" if cancelled else "CONFIRMED"),
        "END:VEVENT", "END:VCALENDAR",
    ]
    return "\r\n".join(map(fold_calendar_line, lines)) + "\r\n"
