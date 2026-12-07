import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import Connection, text

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]


class QuestionDraft(BaseModel):
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    choices: list[Title] = Field(min_length=2, max_length=10)
    answer: int = Field(ge=1, le=10)

    @model_validator(mode="after")
    def check_answer(self):
        if self.answer > len(self.choices) or len(set(self.choices)) != len(self.choices):
            raise ValueError("Choose one correct answer and use distinct choices.")
        return self


class QuizDraft(BaseModel):
    offering_id: UUID
    title: Title
    due_at: AwareDatetime
    duration_minutes: int = Field(ge=1, le=180)
    attempt_limit: int = Field(ge=1, le=10)
    questions: list[QuestionDraft] = Field(min_length=1, max_length=100)


class AssignmentPolicy(BaseModel):
    attempt_limit: int | None = Field(default=None, ge=1, le=100)
    late_until: AwareDatetime | None = None


def workspace(connection: Connection) -> dict:
    return {
        "courses": [dict(row) for row in connection.execute(text("SELECT * FROM portal.assessment_courses()")).mappings()],
        "quizzes": [dict(row) for row in connection.execute(text("SELECT * FROM portal.authored_quizzes()")).mappings()],
        "authored_assignments": [dict(row) for row in connection.execute(text("SELECT * FROM portal.authored_assignments()")).mappings()],
        "assignments": [dict(row) for row in connection.execute(text("SELECT * FROM portal.assignment_policy_rows()")).mappings()],
    }


def save_quiz(connection: Connection, quiz_id: UUID, quiz: QuizDraft) -> None:
    values = quiz.model_dump(exclude={"questions"})
    values["items"] = json.dumps([item.model_dump() for item in quiz.questions])
    outcome = connection.scalar(text("""
        SELECT portal.save_authored_quiz(:id,:offering_id,:title,:due_at,:duration_minutes,:attempt_limit,CAST(:items AS jsonb))
    """), {"id": quiz_id, **values})
    check(outcome)


def publish_quiz(connection: Connection, quiz_id: UUID) -> None:
    check(connection.scalar(text("SELECT portal.publish_authored_quiz(:id)"), {"id": quiz_id}))


def set_policy(connection: Connection, assignment: UUID, policy: AssignmentPolicy) -> None:
    check(connection.scalar(text("SELECT portal.set_assignment_policy(:id,:attempt_limit,:late_until)"),
                            {"id": assignment, **policy.model_dump()}))


def check(outcome: str) -> None:
    if outcome == "ok":
        return
    errors = {"missing": (404, "Assessment not found in your assigned courses"),
              "closed": (409, "Published quizzes are locked. Create a new quiz to change questions."),
              "invalid": (422, "Check the quiz questions and deadline or assignment settings.")}
    raise HTTPException(*errors[outcome])


class AssignmentDraft(BaseModel):
    offering_id: UUID
    title: Title
    instructions: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]
    due_at: AwareDatetime
    maximum_marks: int = Field(ge=1, le=10000)
    file_types: set[Literal["pdf", "docx", "zip"]] = Field(min_length=1)


def assignment_command(connection: Connection, assignment_id: UUID, draft: AssignmentDraft | None = None) -> None:
    if draft is None:
        outcome = connection.scalar(text("SELECT portal.publish_authored_assignment(:id)"), {"id": assignment_id})
    else:
        values = draft.model_dump()
        values["file_types"] = sorted(draft.file_types)
        outcome = connection.scalar(text("""
            SELECT portal.save_authored_assignment(:id,:offering_id,:title,:instructions,:due_at,:maximum_marks,:file_types)
        """), {"id": assignment_id, **values})
    if outcome == "closed":
        raise HTTPException(409, "Published assignment details are locked.")
    check(outcome)
