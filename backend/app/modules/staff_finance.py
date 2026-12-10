"""Finance request models for the shared fee ledger."""

import json
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from sqlalchemy import Connection, text
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.modules import staff_operations as operations

Money = Annotated[int, Field(strict=True, ge=1, le=10_000_000_000)]
Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class StaffInvoiceCreate(BaseModel):
    id: UUID
    student_id: UUID
    reference: Reference
    description: operations.Title
    due_on: date
    amount_paise: Money


class BulkInvoices(BaseModel):
    invoices: Annotated[list[StaffInvoiceCreate], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def reject_duplicates(self):
        ids = {row.id for row in self.invoices}
        keys = {(row.student_id, row.reference) for row in self.invoices}
        if len(ids) != len(self.invoices) or len(keys) != len(self.invoices):
            raise ValueError("Each invoice ID and student-reference pair must be unique.")
        return self


def bulk_preview(connection: Connection, body: BulkInvoices) -> list[dict]:
    payload = json.dumps([invoice.model_dump(mode="json") for invoice in body.invoices])
    results = operations.rows(connection, "SELECT * FROM portal.preview_finance_invoices(CAST(:batch AS jsonb))",
                              {"batch": payload})
    by_id = {row["id"]: row for row in results}
    return [by_id.get(invoice.id, {"id": invoice.id, "status": "student_unavailable"}) for invoice in body.invoices]


def issue(connection: Connection, invoice: StaffInvoiceCreate) -> None:
    operations.run(connection, """
        SELECT portal.issue_finance_invoice(:id,:student_id,:reference,:description,:due_on,:amount_paise)
    """, invoice.model_dump())


class FeeAdjustmentRequest(BaseModel):
    id: UUID
    invoice_id: UUID
    payment_id: UUID | None = None
    kind: Literal["concession", "discount", "scholarship", "refund"]
    amount_paise: Money
    reason: operations.Note

    @model_validator(mode="after")
    def validate_payment_link(self):
        if (self.kind == "refund") != (self.payment_id is not None):
            raise ValueError("Only a refund requires an original payment.")
        return self


class FeeReminderPolicy(BaseModel):
    enabled: bool


class FeeAdjustmentDecision(BaseModel):
    outcome: Literal["approved", "rejected"]
    reason: operations.Note


class OfflineRefundReference(BaseModel):
    reference: Reference


class ExternalFeePolicy(BaseModel):
    enabled: bool
    interval_days: Annotated[int, Field(strict=True, ge=1, le=365)]
