from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Connection, text

from app.modules import assignments

DocumentKind = Literal["identity", "prior_marksheet", "category", "bonafide", "transfer", "transcript"]
Decision = Literal["issued", "verified", "rejected"]


def listing(connection: Connection) -> list[dict]:
    rows = connection.execute(text("""
        SELECT id,kind,purpose,status,review_note,reviewed_at,submitted_at,
            attachment IS NOT NULL AS has_attachment, issued_pdf IS NOT NULL AS has_certificate
        FROM portal.student_documents ORDER BY submitted_at DESC,id LIMIT 100
    """)).mappings()
    return [dict(row) for row in rows]


def validate_submission(body: assignments.SubmissionInput, data: bytes | None) -> str:
    reason = body.comment.strip()
    if not reason or len(reason) > 1000:
        raise HTTPException(422, "Enter a purpose or reason of up to 1000 characters.")
    if data is not None:
        assignments.validate_pdf(body.attachment.filename, data)
    return reason


def submit(connection: Connection, institution: UUID, student: UUID, operation: UUID, kind: DocumentKind,
           purpose: str, data: bytes | None) -> None:
    if kind in {"identity", "prior_marksheet", "category"} and data is None:
        raise HTTPException(422, "Attach a PDF for this document type.")
    values = {"institution": institution, "student": student, "id": operation,
              "kind": kind, "purpose": purpose, "data": data}
    outcome = connection.scalar(text("""
        INSERT INTO portal.student_documents (institution_id,id,user_id,kind,purpose,attachment)
        VALUES (:institution,:id,:student,:kind,:purpose,:data) ON CONFLICT DO NOTHING RETURNING id
    """), values)
    if outcome is None and not connection.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM portal.student_documents WHERE id = :id AND kind = :kind
          AND purpose = :purpose AND attachment IS NOT DISTINCT FROM :data)
    """), values):
        raise HTTPException(409, "This document reference is already in use")


def download(connection: Connection, document: UUID, issued: bool) -> bytes:
    column = "issued_pdf" if issued else "attachment"
    data = connection.scalar(text(f"SELECT {column} FROM portal.student_documents WHERE id = :id"), {"id": document})
    if data is None:
        raise HTTPException(404, "Document not available")
    return data


def review_queue(connection: Connection) -> list[dict]:
    return [dict(row) for row in connection.execute(text("SELECT * FROM portal.document_review_queue()")).mappings()]


def review_file(connection: Connection, document: UUID) -> bytes:
    data = connection.scalar(text("SELECT portal.audit_legacy_proof(:id,'document_proof')"), {"id": document})
    if data is None:
        raise HTTPException(404, "Document not available for review")
    return data


def decide(connection: Connection, document: UUID, decision: Decision, note: str, data: bytes | None) -> None:
    outcome = connection.scalar(text("SELECT portal.decide_student_document(:id,:status,:note,:pdf)"),
                                {"id": document, "status": decision, "note": note, "pdf": data})
    if outcome != "ok":
        errors = {"missing": (404, "Document not available for review"),
                  "conflict": (409, "This request already has a decision"),
                  "invalid": (422, "The selected decision or PDF does not apply to this document")}
        raise HTTPException(*errors[outcome])
