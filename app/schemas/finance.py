from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

FinanceDirectionLiteral = Literal["in", "out"]
InputCurrencyLiteral = Literal["usd", "rub"]
CounterpartyTypeLiteral = Literal["general", "employee", "vendor"]
AssetTypeLiteral = Literal["consumable", "fixed_asset"]


class FinanceCategoryCreate(BaseModel):
    direction: FinanceDirectionLiteral
    code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)


class FinanceCategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    is_active: bool | None = None


class FinanceCategoryResponse(BaseModel):
    id: str
    direction: FinanceDirectionLiteral
    code: str
    name: str
    is_active: bool


class FinanceCounterpartyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    type: CounterpartyTypeLiteral = "general"
    linked_user_id: str | None = None
    notes: str | None = Field(default=None, max_length=512)


class FinanceCounterpartyResponse(BaseModel):
    id: str
    name: str
    type: CounterpartyTypeLiteral
    linked_user_id: str | None
    is_active: bool
    notes: str | None
    is_employee: bool = False
    sort_order: int = 0


class FinanceCounterpartyReorder(BaseModel):
    ordered_ids: list[str] = Field(min_length=1)


class FinanceCounterpartyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=256)
    notes: str | None = Field(default=None, max_length=512)
    is_active: bool | None = None


class FinanceBulkDeactivate(BaseModel):
    ids: list[str] = Field(min_length=1)


class FinanceTransactionCreate(BaseModel):
    direction: FinanceDirectionLiteral
    category_id: str
    counterparty_id: str | None = None
    transaction_date: date
    input_currency: InputCurrencyLiteral = "rub"
    input_amount: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=4)
    fx_rub_per_usd: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    total_amount: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=2)
    unit_price: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=2)
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=4)
    indicator: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=512)
    notes: str | None = Field(default=None, max_length=512)
    purchase_place: str | None = Field(default=None, max_length=256)
    confirm_immediately: bool = False


class FinanceTransactionRevise(BaseModel):
    transaction_date: date | None = None
    input_currency: InputCurrencyLiteral | None = None
    input_amount: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=4)
    fx_rub_per_usd: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    total_amount: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=2)
    description: str | None = Field(default=None, max_length=512)
    notes: str | None = Field(default=None, max_length=512)
    purchase_place: str | None = Field(default=None, max_length=256)
    category_id: str | None = None
    counterparty_id: str | None = None
    reason: str | None = Field(default=None, max_length=512)


class FinanceTransactionVoid(BaseModel):
    void_reason: str = Field(min_length=1, max_length=512)
    sync_receipt_claim: bool = False


class FinanceTransactionResponse(BaseModel):
    id: str
    transaction_date: date
    direction: FinanceDirectionLiteral
    category_id: str
    counterparty_id: str | None
    indicator: str | None = None
    unit_price: str | None = None
    quantity: str | None = None
    total_amount: str
    input_currency: InputCurrencyLiteral
    input_amount: str
    fx_rub_per_usd: str
    amount_usd: str
    amount_rub: str
    description: str | None
    notes: str | None
    purchase_place: str | None
    status: str
    assignment_receipt_claim_id: str | None
    asset_id: str | None = None
    is_receipt_linked: bool = False
    revision_allowed: bool = True
    void_requires_receipt_sync: bool = False
    created_at: datetime
    updated_at: datetime


class FinanceTransactionDetailResponse(FinanceTransactionResponse):
    revisions: list[dict]
    audit_events: list[dict]


class ReceiptIntegrityReport(BaseModel):
    issue_count: int
    issues: list[dict]


class FinanceSummaryResponse(BaseModel):
    year: int
    month: int | None
    period_income: str
    period_expense: str
    period_net: str
    cumulative_balance: str
    period_income_usd: str
    period_expense_usd: str
    period_net_usd: str
    cumulative_balance_usd: str
    period_income_rub: str
    period_expense_rub: str
    period_net_rub: str
    cumulative_balance_rub: str


class DefaultExchangeRateResponse(BaseModel):
    fx_rub_per_usd: str


class DefaultExchangeRateUpdate(BaseModel):
    fx_rub_per_usd: Decimal = Field(gt=0, max_digits=18, decimal_places=6)


class MonthlyLedgerItem(BaseModel):
    month: int
    income: str
    expense: str
    net: str


class AllowanceCreate(BaseModel):
    employee_user_id: str
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    paid_at: date
    note: str | None = Field(default=None, max_length=512)
    counterparty_id: str | None = None


class AssetPurchaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    asset_type: AssetTypeLiteral
    purchase_amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    purchased_at: date
    counterparty_id: str | None = None
    notes: str | None = Field(default=None, max_length=512)


class BackfillReceiptClaimsResponse(BaseModel):
    created: int
    skipped: int
    errors: list[dict]
