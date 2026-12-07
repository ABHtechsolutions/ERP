from typing import Annotated
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import Connection, text


class StudentProfile(BaseModel):
    id: UUID
    institution: str
    name: str
    roll_number: str
    program: str
    semester: int
    email: str | None
    mobile: str | None
    emergency_contact: str | None
    address: str | None
    email_notifications: bool
    sms_notifications: bool


Phone = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=6, max_length=25, pattern=r"^\+?[0-9][0-9 ()-]+$"),
]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile: Phone | None = None
    emergency_contact: Phone | None = None
    address: Address | None = None
    email_notifications: bool = False
    sms_notifications: bool = False


def read_profile(connection: Connection, institution_id: UUID, user_id: UUID) -> StudentProfile:
    row = connection.execute(text("""
        SELECT s.id, i.name AS institution, s.full_name AS name, s.roll_number,
               p.name AS program, s.semester, s.email, s.mobile, s.emergency_contact, s.address, s.email_notifications, s.sms_notifications
        FROM portal.students AS s
        JOIN portal.institutions AS i ON i.id = s.institution_id
        JOIN portal.programs AS p ON (p.institution_id, p.id) = (s.institution_id, s.program_id)
        WHERE s.institution_id = :institution AND s.user_id = :user_id
    """), {"institution": institution_id, "user_id": user_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Student profile not found")
    return StudentProfile.model_validate(dict(row))


def update_profile(
    connection: Connection, institution_id: UUID, user_id: UUID, update: ProfileUpdate
) -> StudentProfile:
    values = update.model_dump(exclude_unset=True)
    if values:
        assignments = [f"{column} = :{column}" for column in ProfileUpdate.model_fields if column in values]
        assignments.append("updated_at = now()")
        connection.execute(text(f"""
            UPDATE portal.students SET {", ".join(assignments)}
            WHERE institution_id = :institution AND user_id = :user_id
        """), {**values, "institution": institution_id, "user_id": user_id})
    return read_profile(connection, institution_id, user_id)
