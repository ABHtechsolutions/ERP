"""Staff account invitations with separately verified activation."""

import secrets
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, StringConstraints, field_validator
from sqlalchemy import Connection, text

from app.modules import admissions, auth, staff_workflows

OperationalRole = Literal[
    "professor", "assistant_professor", "mentor", "hod", "admissions", "finance",
    "exam_cell", "academic_coordinator", "hr", "support", "hostel_transport",
]


class Invitation(BaseModel):
    id: UUID
    full_name: admissions.ShortText
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]
    staff_identifier: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=64,
                                                        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]
    role: OperationalRole

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return admissions.Lead.normalize_email(value)

    @field_validator("staff_identifier")
    @classmethod
    def normalize_identifier(cls, value: str) -> str:
        return value.lower()


class StaffInvitationGrant(admissions.ApplicantToken):
    invitation_id: UUID
    expires_in: int = 48 * 60 * 60


class AccountStatus(BaseModel):
    enabled: bool


class RoleStatus(BaseModel):
    role: OperationalRole
    enabled: bool


def directory(connection: Connection) -> list[dict]:
    return [dict(row) for row in connection.execute(text("SELECT * FROM portal.staff_directory()")).mappings()]


def invite(connection: Connection, body: Invitation) -> StaffInvitationGrant:
    token = secrets.token_urlsafe(32)
    staff_workflows.require_ok(connection.scalar(text("""
        SELECT portal.invite_staff(:id,:full_name,:email,:staff_identifier,:role,:digest)
    """), {**body.model_dump(), "digest": auth.digest(token)}))
    return StaffInvitationGrant(invitation_id=body.id, token=token)


def claim(connection: Connection, invitation: UUID, body: admissions.Claim) -> None:
    query = text("SELECT portal.claim_staff_invitation(:id,:digest,:hash)")
    params = {"id": invitation, "digest": auth.digest(body.token), "hash": None}
    staff_workflows.require_ok(connection.scalar(query, params))
    staff_workflows.require_ok(connection.scalar(query, {**params, "hash": auth.PASSWORDS.hash(body.password)}))


def set_status(connection: Connection, user: UUID, enabled: bool) -> None:
    staff_workflows.require_ok(connection.scalar(text("SELECT portal.staff_account_status(:user,:enabled)"),
                                 {"user": user, "enabled": enabled}))


def set_role(connection: Connection, user: UUID, body: RoleStatus) -> None:
    staff_workflows.require_ok(connection.scalar(text("SELECT portal.staff_set_operational_role(:user,:role,:enabled)"),
                                 {"user": user, **body.model_dump()}))
