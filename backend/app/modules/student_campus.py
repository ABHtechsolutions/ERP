"""Student campus and career workflows using the authenticated PostgreSQL scope."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, StringConstraints
from sqlalchemy import Connection, text

Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Long = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class CareerProfile(BaseModel):
    headline: Short
    skills: Long
    projects: Long
    links: Long


class OfferDecision(BaseModel):
    outcome: Literal["accepted", "declined"]


class AlumniRequest(BaseModel):
    message: Message


class ChatMessage(BaseModel):
    id: UUID
    body: Message


def rows(connection: Connection, statement: str, **params) -> list[dict]:
    return [dict(row) for row in connection.execute(text(statement), params).mappings()]


def library(connection: Connection, query: str) -> dict:
    return {
        "books": rows(connection, """
            SELECT b.id,b.title,b.author,b.isbn,b.shelf,b.copies,a.available
            FROM portal.library_books b JOIN portal.library_availability() a ON a.book_id=b.id
            WHERE strpos(lower(concat_ws(' ',b.title,b.author,b.isbn)),lower(:query))>0 OR :query=''
            ORDER BY b.title,b.id LIMIT 100
        """, query=query.strip()),
        "loans": rows(connection, """
            SELECT l.id,l.book_id,b.title,l.due_on,l.renewals,l.due_on<CURRENT_DATE AS overdue
            FROM portal.library_loans l JOIN portal.library_books b
              ON (b.institution_id,b.id)=(l.institution_id,l.book_id)
            WHERE l.returned_at IS NULL ORDER BY l.due_on,l.id LIMIT 100
        """),
        "reservations": rows(connection, """
            SELECT r.id,r.book_id,b.title,r.created_at FROM portal.library_reservations r JOIN portal.library_books b
              ON (b.institution_id,b.id)=(r.institution_id,r.book_id)
            ORDER BY r.created_at DESC,r.id LIMIT 100
        """),
        "resources": rows(connection, "SELECT id,title,description,url FROM portal.library_resources ORDER BY title,id LIMIT 100"),
    }


def career(connection: Connection) -> dict:
    return {
        "openings": rows(connection, """
            SELECT o.id,o.company,o.title,o.kind,o.location,o.pay,o.description,o.min_cgpa,o.closes_at,
              a.status AS application_status,
              o.closes_at>statement_timestamp() AND
                (o.min_cgpa=0 OR coalesce((SELECT r.cgpa FROM portal.term_results r
                  WHERE r.published_at<=statement_timestamp() ORDER BY r.published_at DESC,r.version DESC,r.id DESC LIMIT 1)
                    >=o.min_cgpa,false)) AS eligible
            FROM portal.career_openings o LEFT JOIN portal.career_applications a
              ON (a.institution_id,a.opening_id)=(o.institution_id,o.id)
            ORDER BY o.closes_at DESC,o.id LIMIT 100
        """),
        "interviews": rows(connection, """
            SELECT i.id,o.title,o.company,i.starts_at,i.mode,i.place FROM portal.career_interviews i
            JOIN portal.career_applications a ON (a.institution_id,a.id)=(i.institution_id,i.application_id)
            JOIN portal.career_openings o ON (o.institution_id,o.id)=(a.institution_id,a.opening_id)
            ORDER BY i.starts_at,i.id LIMIT 100
        """),
        "offers": rows(connection, """
            SELECT f.id,o.title,o.company,f.pay,f.respond_by,f.status,
              f.status='open' AND f.respond_by>=CURRENT_DATE AS can_respond
            FROM portal.career_offers f
            JOIN portal.career_applications a ON (a.institution_id,a.id)=(f.institution_id,f.application_id)
            JOIN portal.career_openings o ON (o.institution_id,o.id)=(a.institution_id,a.opening_id)
            ORDER BY f.respond_by,f.id LIMIT 100
        """),
        "profile": next(iter(rows(connection, "SELECT headline,skills,projects,links FROM portal.career_profiles")), None),
    }


def alumni(connection: Connection) -> dict:
    return {
        "clearances": rows(connection, "SELECT id,department,status,note FROM portal.graduation_clearances ORDER BY department,id"),
        "mentors": rows(connection, """
            SELECT m.id,m.name,m.department,m.about,r.status AS request_status
            FROM portal.alumni_contacts m LEFT JOIN portal.alumni_requests r
              ON (r.institution_id,r.contact_id)=(m.institution_id,m.id)
            WHERE m.active ORDER BY m.name,m.id LIMIT 100
        """),
    }


def change(connection: Connection, operation: str, target: UUID, detail: str | None = None) -> None:
    if not connection.scalar(text("SELECT portal.student_campus_write(:operation,:target,:detail)"),
                             {"operation": operation, "target": target, "detail": detail}):
        raise HTTPException(409, "The record is unavailable or the action is no longer permitted")


def save_profile(connection: Connection, profile: CareerProfile) -> None:
    connection.execute(text("SELECT portal.save_career_profile(:headline,:skills,:projects,:links)"), profile.model_dump())


def chat(connection: Connection, contact: UUID | None = None) -> dict:
    contacts = rows(connection, "SELECT * FROM portal.campus_chat_contacts()")
    if contact is None:
        return {"contacts": contacts}
    selected = next((item for item in contacts if item["id"] == contact), None)
    if selected is None:
        raise HTTPException(404, "Chat not available")
    messages = rows(connection, "SELECT * FROM portal.campus_chat_thread(:contact)", contact=contact)
    return {"contact": selected, "messages": list(reversed(messages))}


def send(connection: Connection, contact: UUID, message: ChatMessage) -> None:
    if not connection.scalar(text("SELECT portal.campus_send_message(:contact,:id,:body)"),
                             {"contact": contact, **message.model_dump()}):
        raise HTTPException(404, "Chat not available")
