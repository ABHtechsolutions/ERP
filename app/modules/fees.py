from typing import Annotated
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, StringConstraints
from sqlalchemy import Connection, text

from app.core.pdf import text_pdf
from app.modules.students import StudentProfile


class OfflineDecision(BaseModel):
    settled: bool
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class SandboxOutcome(BaseModel):
    settled: bool


def summary(connection: Connection) -> dict:
    rows = connection.execute(text("""
        SELECT i.id, i.reference, i.description, i.due_on, i.amount_paise,
           COALESCE(SUM(p.amount_paise) FILTER (WHERE p.status = 'settled'), 0)::bigint AS paid_paise
        FROM portal.fee_invoices i LEFT JOIN portal.fee_payments p
           ON (p.institution_id,p.invoice_id) = (i.institution_id,i.id)
        GROUP BY i.institution_id,i.id ORDER BY i.due_on,i.id
    """)).mappings()
    invoices = [{**row, "outstanding_paise": row.amount_paise - row.paid_paise} for row in rows]
    return {
        "invoices": invoices,
        "total_paise": sum(item["amount_paise"] for item in invoices),
        "paid_paise": sum(item["paid_paise"] for item in invoices),
        "outstanding_paise": sum(item["outstanding_paise"] for item in invoices),
        "next_due_on": next((item["due_on"] for item in invoices if item["outstanding_paise"] > 0), None),
    }


def overview(connection: Connection) -> dict:
    history = connection.execute(text("""
        SELECT p.id,i.reference,p.method,p.mode,p.status,p.amount_paise,p.created_at,p.verified_at,p.verification_note
        FROM portal.fee_payments p JOIN portal.fee_invoices i ON (i.institution_id,i.id) = (p.institution_id,p.invoice_id)
        ORDER BY p.created_at DESC,p.id LIMIT 100
    """)).mappings()
    return {**summary(connection), "payments": [dict(row) for row in history]}


def fee_structure(connection: Connection, profile: StudentProfile) -> bytes:
    details = summary(connection)
    if not details["invoices"]:
        raise HTTPException(404, "No fee structure is available")

    def amount(paise: int) -> str:
        rupees, remainder = divmod(paise, 100)
        return f"INR {rupees:,}.{remainder:02d}"

    lines = [profile.institution, "Fee structure and invoice schedule", f"Student {profile.name} ({profile.roll_number})",
             f"Total {amount(details['total_paise'])} | Paid {amount(details['paid_paise'])} | "
             f"Outstanding {amount(details['outstanding_paise'])}", ""]
    for row in details["invoices"]:
        lines.extend([f"{row['reference']} | {row['description']}",
                      f"Due {row['due_on']:%d %b %Y} | Amount {amount(row['amount_paise'])} | "
                      f"Outstanding {amount(row['outstanding_paise'])}", ""])
    return text_pdf(lines)


def start(connection: Connection, invoice_id: UUID, operation: UUID, method: str, proof: bytes | None) -> None:
    outcome = connection.scalar(text("SELECT portal.begin_fee_payment(:invoice,:id,:method,:proof)"),
                                {"invoice": invoice_id, "id": operation, "method": method, "proof": proof})
    check_outcome(outcome)


def settle(connection: Connection, payment: UUID, success: bool, *, sandbox: bool, note: str) -> None:
    outcome = connection.scalar(text("SELECT portal.settle_fee_payment(:id,:success,:sandbox,:note)"),
                                {"id": payment, "success": success, "sandbox": sandbox, "note": note})
    check_outcome(outcome)


def check_outcome(outcome: str) -> None:
    if outcome == "ok":
        return
    errors = {"missing": (404, "Invoice or payment not found"), "disabled": (409, "Online payments are unavailable"),
              "conflict": (409, "The payment no longer matches the invoice or its verified outcome"),
              "closed": (409, "This invoice has been paid"), "pending": (409, "A payment is already awaiting verification")}
    raise HTTPException(*errors[outcome])


def receipt(connection: Connection, payment: UUID, profile: StudentProfile) -> bytes:
    row = connection.execute(text("""
        SELECT p.amount_paise,p.mode,p.method,p.verified_at,i.reference
        FROM portal.fee_payments p JOIN portal.fee_invoices i ON (i.institution_id,i.id) = (p.institution_id,p.invoice_id)
        WHERE p.id = :id AND p.status = 'settled'
    """), {"id": payment}).one_or_none()
    if row is None:
        raise HTTPException(404, "Settled payment receipt not found")
    rupees, paise = divmod(row.amount_paise, 100)
    return text_pdf([profile.institution, "Sandbox receipt (fictional)" if row.mode == "sandbox" else "Payment receipt",
                    f"Receipt {payment}", f"Invoice {row.reference}", f"Student {profile.name}",
                    f"Amount INR {rupees:,}.{paise:02d}", f"Method {row.method}", f"Verified {row.verified_at:%d %b %Y}"])


def offline_queue(connection: Connection) -> list[dict]:
    return [dict(row) for row in connection.execute(text("SELECT * FROM portal.offline_fee_payments()")).mappings()]


def offline_proof(connection: Connection, payment: UUID) -> bytes:
    data = connection.scalar(text("SELECT portal.offline_fee_proof(:id)"), {"id": payment})
    if data is None:
        raise HTTPException(404, "Payment evidence not found")
    return data
