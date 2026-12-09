"""Requests for additional institution restrictions on existing Staff permissions."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, StringConstraints

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class PolicyRequest(BaseModel):
    id: UUID
    role: Literal["management", "user_admin", "professor", "assistant_professor", "mentor",
                  "hod", "academic_coordinator", "finance", "hr"]
    capability: Literal["targeted_notices", "staff_invitation", "report_export"]
    blocked: bool
    reason: Note


class PolicyDecision(BaseModel):
    approve: bool
    note: Note
