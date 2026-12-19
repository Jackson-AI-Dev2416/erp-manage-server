import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, Enum, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [str(m.value) for m in enum_cls]


class FinanceDirection(str, enum.Enum):
    IN = "in"
    OUT = "out"


class FinanceInputCurrency(str, enum.Enum):
    USD = "usd"
    RUB = "rub"


class FinanceTransactionStatus(str, enum.Enum):
    PENDING_CONFIRM = "pending_confirm"
    CONFIRMED = "confirmed"
    VOIDED = "voided"


class CounterpartyType(str, enum.Enum):
    GENERAL = "general"
    EMPLOYEE = "employee"
    VENDOR = "vendor"


class CompanyAssetType(str, enum.Enum):
    CONSUMABLE = "consumable"
    FIXED_ASSET = "fixed_asset"


class CompanyAssetStatus(str, enum.Enum):
    IN_USE = "in_use"
    DISPOSED = "disposed"
    LOST = "lost"


class FinanceCategory(Base):
    __tablename__ = "finance_categories"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    direction: Mapped[FinanceDirection] = mapped_column(
        Enum(
            FinanceDirection,
            name="finance_direction",
            native_enum=False,
            length=8,
            values_callable=_enum_values,
        )
    )
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class FinanceCounterparty(Base):
    __tablename__ = "finance_counterparties"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(256))
    type: Mapped[CounterpartyType] = mapped_column(
        Enum(
            CounterpartyType,
            name="finance_counterparty_type",
            native_enum=False,
            length=16,
            values_callable=_enum_values,
        ),
        default=CounterpartyType.GENERAL,
    )
    linked_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str | None] = mapped_column(String(512), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class FinanceTransaction(Base):
    __tablename__ = "finance_transactions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    transaction_date: Mapped[date] = mapped_column(Date, index=True)
    direction: Mapped[FinanceDirection] = mapped_column(
        Enum(
            FinanceDirection,
            name="finance_direction",
            native_enum=False,
            length=8,
            values_callable=_enum_values,
        ),
        index=True,
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("finance_categories.id", ondelete="RESTRICT")
    )
    counterparty_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("finance_counterparties.id", ondelete="SET NULL"), nullable=True
    )
    indicator: Mapped[str | None] = mapped_column(String(128), nullable=True)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    input_currency: Mapped[FinanceInputCurrency] = mapped_column(
        Enum(
            FinanceInputCurrency,
            name="finance_input_currency",
            native_enum=False,
            length=3,
            values_callable=_enum_values,
        ),
        default=FinanceInputCurrency.USD,
    )
    input_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    fx_rub_per_usd: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    amount_rub: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    description: Mapped[str | None] = mapped_column(String(512), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(512), nullable=True)
    purchase_place: Mapped[str | None] = mapped_column(String(256), nullable=True)
    status: Mapped[FinanceTransactionStatus] = mapped_column(
        Enum(
            FinanceTransactionStatus,
            name="finance_transaction_status",
            native_enum=False,
            length=16,
            values_callable=_enum_values,
        ),
        default=FinanceTransactionStatus.CONFIRMED,
    )
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    void_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    assignment_receipt_claim_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("assignment_receipt_claims.id", ondelete="RESTRICT"),
        unique=True,
        nullable=True,
    )
    asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("company_assets.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class FinanceTransactionRevision(Base):
    __tablename__ = "finance_transaction_revisions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("finance_transactions.id", ondelete="CASCADE")
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    before_snapshot: Mapped[dict] = mapped_column(JSONB)
    after_snapshot: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class FinanceAuditEvent(Base):
    __tablename__ = "finance_audit_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(64))
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("finance_transactions.id", ondelete="SET NULL"), nullable=True
    )
    detail: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CompanyAsset(Base):
    __tablename__ = "company_assets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(256))
    asset_type: Mapped[CompanyAssetType] = mapped_column(
        Enum(
            CompanyAssetType,
            name="company_asset_type",
            native_enum=False,
            length=16,
            values_callable=_enum_values,
        )
    )
    purchase_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    purchased_at: Mapped[date] = mapped_column(Date)
    status: Mapped[CompanyAssetStatus] = mapped_column(
        Enum(
            CompanyAssetStatus,
            name="company_asset_status",
            native_enum=False,
            length=16,
            values_callable=_enum_values,
        ),
        default=CompanyAssetStatus.IN_USE,
    )
    finance_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("finance_transactions.id", ondelete="RESTRICT"),
        unique=True,
        nullable=True,
    )
    notes: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AllowancePayment(Base):
    __tablename__ = "allowance_payments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employee_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    paid_at: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(512), nullable=True)
    finance_transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("finance_transactions.id", ondelete="RESTRICT"),
        unique=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
