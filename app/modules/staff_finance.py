"""Finance request models for the shared fee ledger."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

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


class FeeAdjustmentDecision(BaseModel):
    outcome: Literal["approved", "rejected"]
    reason: operations.Note


class OfflineRefundReference(BaseModel):
    reference: Reference
