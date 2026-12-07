import json
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text


class Quiz(BaseModel):
    id: UUID
    title: str
    course_code: str
    course_title: str
    due_at: datetime
    duration_minutes: int
    attempt_limit: int
    attempts_used: int
    active_attempt: UUID | None
    latest_attempt: UUID | None
    score: int | None
    maximum_marks: int | None
    can_start: bool


class Attempt(BaseModel):
    id: UUID
    quiz_id: UUID
    attempt_number: int
    expires_at: datetime
    submitted_at: datetime | None
    score: int | None
    maximum_marks: int | None


class Question(BaseModel):
    position: int
    prompt: str
    choices: list[str]


class QuizAttempt(Attempt):
    title: str
    questions: list[Question]


class QuizAnswers(BaseModel):
    answers: dict[Annotated[int, Field(ge=1, le=100)], Annotated[int, Field(ge=1, le=10)]] = Field(max_length=100)


def list_quizzes(connection: Connection, *, offering_id: UUID | None = None) -> list[Quiz]:
    rows = connection.execute(text("""
        SELECT q.id, q.title, c.code AS course_code, c.title AS course_title, q.due_at,
               q.duration_minutes, q.attempt_limit, COALESCE(a.attempt_number, 0) AS attempts_used,
               a.id AS latest_attempt, a.score, a.maximum_marks,
               CASE WHEN a.submitted_at IS NULL AND a.expires_at > statement_timestamp() THEN a.id END AS active_attempt,
               q.due_at > statement_timestamp() AND COALESCE(a.attempt_number, 0) < q.attempt_limit
                  AND EXISTS (SELECT 1 FROM portal.quiz_questions WHERE quiz_id = q.id) AS can_start
        FROM portal.quizzes q
        JOIN portal.course_offerings o ON (o.institution_id, o.id) = (q.institution_id, q.offering_id)
        JOIN portal.courses c ON (c.institution_id, c.id) = (o.institution_id, o.course_id)
        LEFT JOIN LATERAL (
            SELECT id, attempt_number, submitted_at, expires_at, score, maximum_marks
            FROM portal.quiz_attempts WHERE quiz_id = q.id
            ORDER BY (CAST(:offering_id AS uuid) IS NOT NULL AND submitted_at IS NOT NULL) DESC, attempt_number DESC LIMIT 1
        ) a ON true
        WHERE CAST(:offering_id AS uuid) IS NULL OR q.offering_id = :offering_id
        ORDER BY q.due_at, q.id
    """), {"offering_id": offering_id}).mappings()
    return [Quiz(**row) for row in rows]


def attempt_detail(connection: Connection, attempt_id: UUID) -> QuizAttempt:
    row = connection.execute(text("""
        SELECT a.id, a.quiz_id, a.attempt_number, a.expires_at, a.submitted_at, a.score, a.maximum_marks, q.title,
               a.submitted_at IS NULL AND a.expires_at > statement_timestamp() AS active
        FROM portal.quiz_attempts a JOIN portal.quizzes q ON (q.institution_id, q.offering_id, q.id) =
            (a.institution_id, a.offering_id, a.quiz_id)
        WHERE a.id = :id
    """), {"id": attempt_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Quiz attempt not found")
    questions = []
    if row.active:
        questions = [Question(**item) for item in connection.execute(text("""
            SELECT position, prompt, choices FROM portal.quiz_questions WHERE quiz_id = :id ORDER BY position
        """), {"id": row.quiz_id}).mappings()]
    return QuizAttempt(**row, questions=questions)


def start(connection: Connection, quiz_id: UUID) -> QuizAttempt:
    if not connection.scalar(text("SELECT EXISTS(SELECT 1 FROM portal.quizzes WHERE id = :id)"), {"id": quiz_id}):
        raise HTTPException(404, "Quiz not found")
    attempt = connection.scalar(text("SELECT portal.start_quiz(:id)"), {"id": quiz_id})
    if attempt is None:
        raise HTTPException(409, "There are no available attempts for this quiz.")
    return attempt_detail(connection, attempt)


def finish(connection: Connection, attempt_id: UUID, response: QuizAnswers) -> QuizAttempt:
    outcome = connection.scalar(
        text("SELECT portal.finish_quiz(:id, CAST(:answers AS jsonb))"),
        {"id": attempt_id, "answers": json.dumps(response.answers)},
    )
    errors = {"missing": (404, "Quiz attempt not found"), "closed": (409, "This quiz attempt is closed."),
              "invalid": (422, "One or more answers do not match the quiz questions.")}
    if outcome != "ok":
        raise HTTPException(*errors[outcome])
    return attempt_detail(connection, attempt_id)
