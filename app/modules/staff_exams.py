"""Department-scoped exam administration over the Student exam records."""

from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, model_validator
from sqlalchemy import Connection, text

from app.core.pdf import text_pdf
from app.modules import staff_operations as operations


class StaffExamSchedule(BaseModel):
    title: operations.Title
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    room: operations.Code | None = None
    status: Literal["scheduled", "cancelled"] = "scheduled"
    published: bool = False

    @model_validator(mode="after")
    def validate_timing(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("The exam must end after it starts.")
        return self


class ExamEligibilityDecision(BaseModel):
    eligibility: Literal["pending", "eligible", "ineligible"]
    reason: operations.Note


def issue_ticket(connection: Connection, exam_id: UUID, student_user_id: UUID) -> None:
    params = {"exam": exam_id, "student": student_user_id}
    candidate = connection.execute(text("SELECT * FROM portal.prepare_exam_ticket(:exam,:student)"),
                                   params).mappings().one_or_none()
    if candidate is None:
        raise HTTPException(404, "Published exam or eligible student not found")
    if candidate["existing_pdf"] is not None:
        return
    pdf = text_pdf([
        candidate["institution_name"], "Exam hall ticket", candidate["title"],
        f"Student: {candidate['student']} ({candidate['roll_number']})",
        f"Starts: {candidate['starts_at']:%d %b %Y %H:%M %Z}",
        f"Ends: {candidate['ends_at']:%d %b %Y %H:%M %Z}",
        f"Room: {candidate['room'] or 'To be announced'}",
        f"Exam: {exam_id}", f"Schedule revision: {candidate['schedule_revision']}",
    ])
    operations.run(connection, "SELECT portal.write_exam_ticket(:exam,:student,:pdf)", {**params, "pdf": pdf})
