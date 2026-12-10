"""Staff human resources and student logistics workflows."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import Connection, text

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class StaffLeaveApplication(BaseModel):
    id: UUID
    start_on: date
    end_on: date
    kind: Literal["annual", "sick", "personal", "unpaid"]
    reason: Note

    @model_validator(mode="after")
    def validate_dates(self):
        if not 0 <= (self.end_on - self.start_on).days <= 365:
            raise ValueError("Choose a leave period of no more than 366 days.")
        return self


class StaffLeaveDecision(BaseModel):
    outcome: Literal["approved", "rejected", "withdrawn"]
    reason: Note


class LeaveCarryover(BaseModel):
    maximum: Annotated[int, Field(ge=0, le=366)]
    expiry: date


class LeaveCalendar(BaseModel):
    weekdays: Annotated[set[Annotated[int, Field(ge=1, le=7)]], Field(min_length=1, max_length=7)]
    holidays: Annotated[set[date], Field(max_length=366)] = Field(default_factory=set)


class TransportStopPrice(BaseModel):
    stop: Title
    fee_paise: Annotated[int, Field(strict=True, ge=0, le=10_000_000_000)] | None


class LogisticsFeeRule(BaseModel):
    mode: Literal["flat", "daily", "monthly"]
    fee_paise: Annotated[int, Field(strict=True, ge=0, le=10_000_000_000)]
    due_offset: Annotated[int, Field(ge=0, le=90)]


class LeaveBalanceAdjustment(BaseModel):
    id: UUID
    employee: UUID
    year_no: Annotated[int, Field(ge=2000, le=2100)]
    category: Literal["annual", "sick", "personal"]
    change_days: Annotated[int, Field(ge=-366, le=366)]
    explanation: Note

    @model_validator(mode="after")
    def nonzero_change(self):
        if not self.change_days:
            raise ValueError("Enter a nonzero number of calendar days.")
        return self


class PayrollInputCreate(BaseModel):
    id: UUID
    employee_id: UUID
    period: date
    kind: Literal["allowance", "deduction", "overtime", "unpaid_leave"]
    amount_paise: Annotated[int, Field(strict=True, ge=1, le=10_000_000_000)]
    note: Note
    leave_id: UUID | None = None

    @model_validator(mode="after")
    def validate_payroll_input(self):
        if self.period.day != 1:
            raise ValueError("Use the first day of the payroll month.")
        if (self.kind == "unpaid_leave") != (self.leave_id is not None):
            raise ValueError("Link an approved unpaid leave record for unpaid leave inputs.")
        return self


class PayrollInputReview(BaseModel):
    outcome: Literal["approved", "rejected"]
    reason: Note


class LogisticsResource(BaseModel):
    kind: Literal["hostel", "transport"]
    code: Code
    title: Title
    stops: list[Title] = Field(default_factory=list, max_length=50)
    capacity: Annotated[int, Field(strict=True, ge=1, le=2000)]
    fee_paise: Annotated[int, Field(strict=True, ge=0, le=10_000_000_000)]
    active: bool = True

    @model_validator(mode="after")
    def validate_stops(self):
        if (self.kind == "transport") != bool(self.stops):
            raise ValueError("Add at least one stop for a transport route and leave stops empty for hostel rooms.")
        if len({stop.casefold() for stop in self.stops}) != len(self.stops):
            raise ValueError("Use distinct route stops.")
        return self


class LogisticsBooking(BaseModel):
    id: UUID
    resource_id: UUID
    student_id: UUID
    start_on: date
    end_on: date
    pickup_stop: Title | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if not 1 <= (self.end_on - self.start_on).days <= 366:
            raise ValueError("The departure date must be after the start date and within 366 days.")
        return self


class LogisticsRelease(BaseModel):
    end_on: date


def run(connection: Connection, statement: str, params: dict) -> None:
    outcome = connection.scalar(text(statement), params)
    if outcome != "ok":
        errors = {
            "missing": (404, "Record unavailable in this workspace"),
            "conflict": (409, "The requested change conflicts with an existing record or state"),
            "invalid": (422, "Check the submitted values and any linked records"),
        }
        raise HTTPException(*errors[outcome])


def rows(connection: Connection, statement: str, params: dict | None = None) -> list[dict]:
    return [dict(row) for row in connection.execute(text(statement), params or {}).mappings()]


def payroll(connection: Connection, period: date) -> list[dict]:
    if period.day != 1:
        raise HTTPException(422, "Use the first day of the payroll month.")
    return rows(connection, "SELECT * FROM portal.payroll_input_list(:period)", {"period": period})


class FacultyAllocation(BaseModel):
    enabled: bool


class CoordinatedClass(BaseModel):
    title: Title
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    classroom: Code | None = None
    instructor_binding_id: UUID | None = None
    live_url: Annotated[str, StringConstraints(max_length=2048, pattern=r"^https://[^\s]+$")] | None = None
    status: Literal["scheduled", "cancelled"] = "scheduled"
    published: bool = False

    @model_validator(mode="after")
    def validate_duration(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("The class must end after it starts.")
        return self


class MentorRiskPolicy(BaseModel):
    overdue_threshold: Annotated[int, Field(strict=True, ge=1, le=1000)] | None


class ProgramDepartment(BaseModel):
    department: UUID | None


class AcademicSection(BaseModel):
    id: UUID
    program: UUID
    term: Annotated[int, Field(strict=True, ge=1, le=32767)]
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    enabled: bool = True
