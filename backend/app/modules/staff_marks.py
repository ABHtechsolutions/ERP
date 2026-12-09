"""Internal marks and independent review for the canonical result draft."""

from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.modules import staff_operations as ops

Score = Annotated[Decimal, Field(ge=0, lt=1_000_000, max_digits=8, decimal_places=2)]


class MarksDraft(BaseModel):
    id: UUID
    student_id: UUID
    semester_id: UUID
    gpa_scale: Annotated[Decimal, Field(gt=0, lt=1000, max_digits=5, decimal_places=2)]


class MarkCommand(BaseModel):
    action: Literal["limits", "submit", "accept", "return", "finalize"]
    value: Score | None = None
    external_limit: Score | None = None
    grade: ops.Code | None = None

    @model_validator(mode="after")
    def validate_command(self):
        actual = (self.value is not None, self.external_limit is not None, self.grade is not None)
        expected = {
            "limits": (True, True, False),
            "submit": (True, False, False),
            "accept": (False, False, False),
            "return": (False, False, False),
            "finalize": (True, False, True),
        }
        if actual != expected[self.action]:
            raise ValueError("Supply only the values required for this marks action.")
        return self


class GradeBand(BaseModel):
    grade: ops.Code
    minimum: Annotated[int, Field(strict=True, ge=0, le=100)]


class GradePolicy(BaseModel):
    bands: Annotated[list[GradeBand], Field(max_length=20)]

    @model_validator(mode="after")
    def complete_scale(self):
        minimums = {band.minimum for band in self.bands}
        grades = {band.grade for band in self.bands}
        if self.bands and (0 not in minimums or len(minimums) != len(self.bands) or len(grades) != len(self.bands)):
            raise ValueError("Use a unique grade and threshold for each band and include a zero-percent band")
        return self
