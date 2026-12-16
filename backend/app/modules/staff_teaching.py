"""Validated requests for scoped curriculum, corrections, and discussions."""

from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.modules import staff_operations as ops, student_services

Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]
Position = Annotated[int, Field(strict=True, gt=0, le=10000)]
AttendanceStatus = Literal["present", "absent", "late", "excused"]


class SyllabusChange(BaseModel):
    kind: Literal["syllabus"]
    body: Body


class UnitChange(BaseModel):
    kind: Literal["unit"]
    id: UUID
    position: Position
    title: ops.Title


class LessonChange(BaseModel):
    kind: Literal["lesson"]
    id: UUID
    parent_id: UUID
    position: Position
    title: ops.Title
    body: Body
    media_type: Literal["video", "pdf", "presentation"] | None = None
    media_url: Annotated[str, StringConstraints(max_length=2048, pattern=r"^https://[^\s]+$")] | None = None

    @model_validator(mode="after")
    def validate_media_pair(self):
        if (self.media_type is None) != (self.media_url is None):
            raise ValueError("Provide both a media type and an HTTPS media link.")
        return self


class MaterialChange(BaseModel):
    kind: Literal["material"]
    id: UUID
    parent_id: UUID
    filename: Annotated[str, StringConstraints(max_length=120, pattern=r"^[A-Za-z0-9_-]+[.]txt$")]
    body: Body


class CurriculumProposal(BaseModel):
    id: UUID
    offering_id: UUID
    change: Annotated[SyllabusChange | UnitChange | LessonChange | MaterialChange, Field(discriminator="kind")]


class CurriculumDecision(BaseModel):
    approve: bool
    reason: ops.Note


class ScopedAttendanceCorrection(student_services.AttendanceCorrection):
    expected_status: AttendanceStatus
    expected_credit: Decimal | None = Field(ge=0, le=1, decimal_places=4)


class DiscussionModeration(BaseModel):
    id: UUID
    action: Literal["reply", "resolved", "reopened"]
    message: ops.Note


class StudentAttendanceRequest(BaseModel):
    id: UUID
    session_id: UUID
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=1000)]


class AttendanceRequestDecision(BaseModel):
    approve: bool
    reason: ops.Note
    expected_status: AttendanceStatus
    expected_credit: Decimal | None = Field(ge=0, le=1, decimal_places=4)
    status: AttendanceStatus
    credit: Decimal | None = Field(ge=0, le=1, decimal_places=4)
