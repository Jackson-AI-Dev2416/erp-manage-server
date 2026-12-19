from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

AssignmentStatusLiteral = Literal["draft", "in_progress", "closed"]
ClaimStatusLiteral = Literal["pending_confirmation", "confirmed", "rejected"]
InputCurrencyLiteral = Literal["usd", "rub"]


class AssignmentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    description: str | None = None
    notes: str | None = None
    owner_user_id: str | None = None
    amount_usd: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    start_date: date | None = None
    due_date: date | None = None
    status: AssignmentStatusLiteral = "draft"


class AssignmentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = None
    notes: str | None = None
    owner_user_id: str | None = None
    amount_usd: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=2)
    start_date: date | None = None
    due_date: date | None = None
    actual_end_date: date | None = None
    progress_percent: int | None = Field(default=None, ge=0, le=100)
    status: AssignmentStatusLiteral | None = None
    status_note: str | None = Field(default=None, max_length=512)


class AssignmentClose(BaseModel):
    close_reason: str | None = Field(default=None, max_length=512)
    mark_completed: bool = True
    actual_end_date: date | None = None


class ReceiptClaimCreate(BaseModel):
    input_currency: InputCurrencyLiteral = "usd"
    input_amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    fx_rub_per_usd: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    note: str | None = Field(default=None, max_length=512)


class ReceiptClaimResponse(BaseModel):
    id: str
    assignment_id: str
    amount_usd: str
    amount_rub: str
    input_currency: InputCurrencyLiteral
    input_amount: str
    fx_rub_per_usd: str
    status: ClaimStatusLiteral
    claimed_by_user_id: str
    claimed_at: datetime
    note: str | None
    confirmed_at: datetime | None
    idempotency_key: str | None = None


class AssignmentResponse(BaseModel):
    id: str
    title: str
    description: str | None
    notes: str | None
    owner_user_id: str
    owner_display_name: str | None = None
    amount_usd: str
    status: AssignmentStatusLiteral
    progress_percent: int
    start_date: date | None
    due_date: date | None
    actual_end_date: date | None = None
    completed_at: datetime | None
    closed_at: datetime | None
    close_reason: str | None
    created_at: datetime
    updated_at: datetime
    confirmed_received_usd: str
    pending_received_usd: str
    remaining_usd: str
    payment_complete: bool


class AssignmentSummary(BaseModel):
    total: int
    draft: int
    in_progress: int
    closed: int
    my_in_progress: int | None = None


class AssignmentAuditItem(BaseModel):
    id: str
    event_type: str
    detail: str | None
    actor_user_id: str | None
    created_at: datetime


class AssignmentStatusHistoryItem(BaseModel):
    id: str
    from_status: str | None
    to_status: str
    note: str | None
    recorded_by_user_id: str | None
    created_at: datetime


class AssignmentOwnerHistoryItem(BaseModel):
    id: str
    previous_owner_user_id: str | None
    new_owner_user_id: str
    changed_by_user_id: str | None
    created_at: datetime


class AssignmentDetailResponse(AssignmentResponse):
    receipt_claims: list[ReceiptClaimResponse]
    audit_events: list[AssignmentAuditItem]
    status_history: list[AssignmentStatusHistoryItem]
    owner_history: list[AssignmentOwnerHistoryItem]
