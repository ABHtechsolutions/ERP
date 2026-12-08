from datetime import datetime
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import Connection, text


class Notification(BaseModel):
    id: UUID
    assignment_id: UUID | None
    leave_request_id: UUID | None
    record_id: UUID | None
    created_at: datetime
    read_at: datetime | None
    kind: str


def record(
    connection: Connection, institution_id: UUID, user_id: UUID, event_key: UUID,
    *, assignment_id: UUID | None = None, leave_request_id: UUID | None = None,
) -> None:
    connection.execute(text("""
        INSERT INTO portal.notifications (institution_id, user_id, event_key, assignment_id, leave_request_id)
        VALUES (:institution_id, :user_id, :event_key, :assignment_id, :leave_request_id)
        ON CONFLICT (institution_id, user_id, event_key) DO NOTHING
    """), {
        "institution_id": institution_id, "user_id": user_id, "event_key": event_key,
        "assignment_id": assignment_id, "leave_request_id": leave_request_id,
    })


def unread_count(connection: Connection) -> int:
    return connection.execute(text("SELECT count(*) FROM portal.notifications WHERE read_at IS NULL AND created_at <= statement_timestamp()")).scalar_one()


def inbox(connection: Connection, limit: int, offset: int) -> list[Notification]:
    rows = connection.execute(text("""
        SELECT id, assignment_id, leave_request_id, record_id, created_at, read_at, kind
        FROM portal.notifications WHERE created_at <= statement_timestamp() ORDER BY created_at DESC, id DESC LIMIT :limit OFFSET :offset
    """), {"limit": limit, "offset": offset}).mappings()
    return [Notification(**row) for row in rows]


def mark_read(connection: Connection, notification_id: UUID) -> None:
    row = connection.execute(text("""
        UPDATE portal.notifications SET read_at = coalesce(read_at, statement_timestamp())
        WHERE id = :id AND created_at <= statement_timestamp() RETURNING id
    """), {"id": notification_id}).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "Notification not found")


def mark_all_read(connection: Connection) -> None:
    connection.execute(text("UPDATE portal.notifications SET read_at = statement_timestamp() WHERE read_at IS NULL AND created_at <= statement_timestamp()"))
