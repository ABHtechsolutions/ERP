"""Staff approval and inbox operations backed by atomic database transitions."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import Connection, text

Kind = Literal["course_publication", "result_publication", "institution_notice"]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]


class ApprovalRequest(BaseModel):
    id: UUID
    kind: Kind
    target: UUID | None = None
    title: Title | None = None
    message: Reason | None = None
    publish_at: datetime | None = None

    @model_validator(mode="after")
    def validate_target(self):
        if self.kind == "institution_notice":
            if self.target is not None or self.title is None or self.message is None:
                raise ValueError("Provide a title and message for an institutional notice.")
            if self.publish_at is not None and self.publish_at.utcoffset() is None:
                raise ValueError("Include a time zone for scheduled publication.")
        elif self.target is None or any(x is not None for x in (self.title, self.message, self.publish_at)):
            raise ValueError("Provide only the record ID for a course or result.")
        return self


class TargetedNotice(BaseModel):
    id: UUID
    audience_code: Literal["program", "course", "mentees"]
    scope_id: UUID | None = None
    subject: Title
    message: Reason
    schedule: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_audience(self):
        if (self.audience_code == "mentees") != (self.scope_id is None):
            raise ValueError("Choose a program or course for this audience.")
        return self


class TargetedNoticeBatch(BaseModel):
    notices: Annotated[list[TargetedNotice], Field(min_length=1, max_length=50)]

    @model_validator(mode="after")
    def require_distinct_notices(self):
        if len({item.id for item in self.notices}) != len(self.notices):
            raise ValueError("Batch notice IDs must be unique.")
        return self


class ApprovalDecision(BaseModel):
    outcome: Literal["approved", "rejected", "changes_requested"]
    reason: Reason


def require_ok(outcome: str) -> None:
    if outcome != "ok":
        errors = {
            "missing": (404, "Approval or record is unavailable in this workspace"),
            "conflict": (409, "The record or approval has already changed"),
            "invalid": (422, "Check the approval data"),
        }
        raise HTTPException(*errors[outcome])


def request_approval(connection: Connection, body: ApprovalRequest) -> None:
    if body.kind == "result_publication" and not connection.scalar(
        text("SELECT portal.check_marks_release(:id)"), {"id": body.target}
    ):
        raise HTTPException(409, "Complete marks entry and review before requesting publication")
    require_ok(connection.scalar(text("""
        SELECT portal.request_staff_approval(:id,:kind,:target,:title,:message,:publish_at)
    """), body.model_dump()))


def decide(connection: Connection, approval_id: UUID, body: ApprovalDecision) -> None:
    require_ok(connection.scalar(text("""
        SELECT portal.decide_staff_approval(:id,:outcome,:reason)
    """), {"id": approval_id, **body.model_dump()}))


def queue(connection: Connection) -> list[dict]:
    return [dict(row) for row in connection.execute(text("SELECT * FROM portal.staff_approval_queue()")).mappings()]


def inbox(connection: Connection) -> list[dict]:
    return [dict(row) for row in connection.execute(text("""
        SELECT * FROM portal.staff_inbox()
        UNION ALL
        SELECT id,NULL,kind,created_at,read_at,NULL,NULL FROM portal.mentor_risk_inbox()
        ORDER BY created_at DESC,id DESC LIMIT 100
    """)).mappings()]


def mark_read(connection: Connection, notification_id: UUID) -> None:
    params = {"id": notification_id}
    if not (connection.scalar(text("SELECT portal.read_staff_notice(:id)"), params)
            or connection.scalar(text("SELECT portal.read_mentor_risk_notice(:id)"), params)):
        raise HTTPException(404, "Notification not found")


def audit(connection: Connection) -> list[dict]:
    return [dict(row) for row in connection.execute(text("SELECT * FROM portal.staff_audit_log()")).mappings()]


class MentorCase(BaseModel):
    id: UUID
    note: Reason
    follow_up_at: datetime | None = None

    @model_validator(mode="after")
    def require_timezone(self):
        if self.follow_up_at is not None and self.follow_up_at.utcoffset() is None:
            raise ValueError("Include a time zone for the follow-up.")
        return self


class GuardianAuthorization(BaseModel):
    reference: Title
    channel: Literal["phone", "email", "meeting"]
    email: Annotated[str, Field(pattern=r"^[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}$", max_length=254)] | None = None
    expires_at: AwareDatetime

    @model_validator(mode="after")
    def match_email_channel(self):
        if (self.channel == "email") != (self.email is not None):
            raise ValueError("Provide a destination only for email authorization.")
        return self


class GuardianAuthorizationRevocation(BaseModel):
    reference: Title


class GuardianFollowup(BaseModel):
    id: UUID
    note: Reason
    follow_up_at: AwareDatetime
    channel: Literal["phone", "email", "meeting"]
    authorization_reference: Title


def mentees(connection: Connection) -> list[dict]:
    return [dict(row) for row in connection.execute(text("SELECT * FROM portal.staff_mentees()")).mappings()]


def mentor_cases(connection: Connection, student: UUID) -> list[dict]:
    return [dict(row) for row in connection.execute(
        text("SELECT * FROM portal.staff_mentor_cases(:id)"), {"id": student}).mappings()]


def save_case(connection: Connection, student: UUID, body: MentorCase) -> None:
    require_ok(connection.scalar(text("SELECT portal.save_staff_mentor_case(:id,:student,:note,:follow_up_at)"),
                                 {"student": student, **body.model_dump()}))


def resolve_case(connection: Connection, case: UUID) -> None:
    require_ok(connection.scalar(text("SELECT portal.resolve_staff_mentor_case(:id)"), {"id": case}))


def require_support_ticket(connection: Connection, ticket: UUID, *, lock: bool = False) -> None:
    if not connection.scalar(text("SELECT portal.staff_support_ticket(:id,:lock)"), {"id": ticket, "lock": lock}):
        raise HTTPException(404, "Ticket not found")
