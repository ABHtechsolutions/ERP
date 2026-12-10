from base64 import b64decode
from binascii import Error as Base64Error
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import BaseModel, StringConstraints, ValidationError, model_validator
from sqlalchemy import Connection, text

from app.modules import assignments

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class TicketSubmission(BaseModel):
    id: UUID
    subject: Title
    body: Message
    category: Literal["academic", "fees", "hostel", "technical", "certificate", "doubt"]
    offering_id: UUID | None = None
    attachment: assignments.Attachment | None = None

    @model_validator(mode="after")
    def course_only_for_doubts(self):
        if (self.category == "doubt") != (self.offering_id is not None):
            raise ValueError("Choose a course only when asking a doubt.")
        return self


class TicketAction(BaseModel):
    id: UUID
    action: Literal["reply", "resolved", "closed", "feedback", "assigned"]
    detail: Message
    assignee_id: UUID | None = None

    @model_validator(mode="after")
    def transfer_requires_assignee(self):
        if (self.action == "assigned") != (self.assignee_id is not None):
            raise ValueError("Select an assignee for a transfer.")
        return self


async def read_submission(request: Request) -> tuple[TicketSubmission, bytes | None]:
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > assignments.MAX_ENCODED_SIZE + 50000:
            raise HTTPException(413, "The attachment must be 5 MB or smaller.")
        raw.extend(chunk)
    try:
        ticket = TicketSubmission.model_validate_json(raw)
        data = b64decode(ticket.attachment.data, validate=True) if ticket.attachment else None
    except (ValidationError, Base64Error, ValueError):
        raise HTTPException(422, "Check the category, subject, description and attachment.") from None
    if data is not None:
        assignments.validate_attachment(ticket.attachment.filename, data)
    return ticket, data


def list_tickets(connection: Connection, user_id: UUID, *, staff: bool = False, limit: int = 100) -> list[dict]:
    scope = "assignee_id" if staff else "user_id"
    rows = connection.execute(text(f"""
        SELECT id, category, subject, status, offering_id, created_at
        FROM portal.support_tickets WHERE {scope} = :user ORDER BY created_at DESC, id DESC LIMIT :limit
    """), {"user": user_id, "limit": limit}).mappings()
    return [dict(row) for row in rows]


def detail(connection: Connection, ticket_id: UUID) -> dict:
    ticket = connection.execute(text("""
        SELECT id, category, subject, status, body, filename, feedback, offering_id, created_at,
               user_id = nullif(current_setting('portal.user_id',true),'')::uuid AS owner
        FROM portal.support_tickets WHERE id = :id
    """), {"id": ticket_id}).mappings().one_or_none()
    if ticket is None:
        raise HTTPException(404, "Ticket not found")
    messages = connection.execute(text("""
        SELECT CASE WHEN e.action = 'assigned' AND :owner THEN 'Reassigned to another authorized responder'
                    ELSE e.detail END AS detail, e.action, e.created_at, e.actor_id = t.user_id AS from_student
        FROM portal.support_events e JOIN portal.support_tickets t
          ON (t.institution_id,t.id) = (e.institution_id,e.ticket_id)
        WHERE e.ticket_id = :id ORDER BY e.created_at, e.id
    """), {"id": ticket_id, "owner": ticket["owner"]}).mappings()
    candidates = []
    if not ticket["owner"] and ticket["status"] == "in_progress":
        candidates = [dict(row) for row in connection.execute(text("""
            SELECT user_id, identifier FROM portal.support_assignees(:id)
        """), {"id": ticket_id}).mappings()]
    return {**ticket, "messages": [dict(row) for row in messages], "assignees": candidates}


def attachment(connection: Connection, ticket_id: UUID):
    file = connection.execute(text("""
        SELECT filename, attachment FROM portal.support_tickets WHERE id = :id AND attachment IS NOT NULL
    """), {"id": ticket_id}).one_or_none()
    if file is None:
        raise HTTPException(404, "Attachment not found")
    return file


def submit(connection: Connection, ticket: TicketSubmission, data: bytes | None) -> dict:
    outcome = connection.scalar(text("""
        SELECT portal.create_support_ticket(:id,:offering_id,:category,:subject,:body,:name,:document)
    """), {**ticket.model_dump(exclude={"attachment"}), "document": data,
           "name": ticket.attachment.filename if ticket.attachment else None})
    if outcome != "ok":
        errors = {"missing": (404, "Student or course not available"),
                  "routing": (409, "No responder has been assigned to this service or course"),
                  "conflict": (409, "This request reference is already in use")}
        raise HTTPException(*errors[outcome])
    return detail(connection, ticket.id)


def apply_action(connection: Connection, ticket: UUID, body: TicketAction) -> dict:
    if body.action == "assigned":
        outcome = connection.scalar(text("SELECT portal.reassign_support_ticket(:ticket,:id,:assignee_id,:detail)"),
                                    {"ticket": ticket, **body.model_dump()})
        if outcome == "ok":
            return {"id": ticket, "reassigned": True}
        errors = {"missing": (404, "Ticket not found"), "conflict": (409, "This ticket cannot be reassigned"),
                  "invalid": (422, "Select an authorized responder and enter a reason")}
        raise HTTPException(*errors[outcome])
    outcome = connection.scalar(text("SELECT portal.update_support_ticket(:ticket,:id,:action,:detail)"),
                                {"ticket": ticket, **body.model_dump()})
    if outcome != "ok":
        errors = {"missing": (404, "Ticket not found"), "conflict": (409, "That action is not available for this ticket"),
                  "invalid": (422, "Enter a message")}
        raise HTTPException(*errors[outcome])
    return detail(connection, ticket)


class CategoryRoute(BaseModel):
    category: Literal["academic", "fees", "hostel", "technical", "certificate"]
    responder: UUID
    enabled: bool
