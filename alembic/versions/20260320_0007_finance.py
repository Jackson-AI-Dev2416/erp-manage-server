"""finance ledger, allowance, assets

Revision ID: 20260320_0007
Revises: 20260320_0006
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260320_0007"
down_revision: Union[str, None] = "20260320_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

finance_direction = sa.Enum("in", "out", name="finance_direction", native_enum=False)
finance_tx_status = sa.Enum(
    "confirmed",
    "voided",
    name="finance_transaction_status",
    native_enum=False,
)
counterparty_type = sa.Enum(
    "general",
    "employee",
    "vendor",
    name="finance_counterparty_type",
    native_enum=False,
)
asset_type = sa.Enum(
    "consumable",
    "fixed_asset",
    name="company_asset_type",
    native_enum=False,
)
asset_status = sa.Enum(
    "in_use",
    "disposed",
    "lost",
    name="company_asset_status",
    native_enum=False,
)


def upgrade() -> None:
    op.create_table(
        "finance_categories",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("direction", finance_direction, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )

    op.create_table(
        "finance_counterparties",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("type", counterparty_type, nullable=False, server_default="general"),
        sa.Column("linked_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("notes", sa.String(length=512), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["linked_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "finance_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("transaction_date", sa.Date(), nullable=False),
        sa.Column("direction", finance_direction, nullable=False),
        sa.Column("category_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("counterparty_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("total_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("description", sa.String(length=512), nullable=True),
        sa.Column("notes", sa.String(length=512), nullable=True),
        sa.Column("purchase_place", sa.String(length=256), nullable=True),
        sa.Column("status", finance_tx_status, nullable=False, server_default="confirmed"),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("void_reason", sa.String(length=512), nullable=True),
        sa.Column(
            "assignment_receipt_claim_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["category_id"], ["finance_categories.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["counterparty_id"], ["finance_counterparties.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["assignment_receipt_claim_id"],
            ["assignment_receipt_claims.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "assignment_receipt_claim_id", name="uq_finance_tx_receipt_claim"
        ),
    )
    op.create_index("ix_finance_transactions_date", "finance_transactions", ["transaction_date"])
    op.create_index("ix_finance_transactions_direction", "finance_transactions", ["direction"])

    op.create_table(
        "finance_transaction_revisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reason", sa.String(length=512), nullable=True),
        sa.Column("before_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("after_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"], ["finance_transactions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "finance_audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("detail", sa.String(length=512), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["transaction_id"], ["finance_transactions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "company_assets",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("asset_type", asset_type, nullable=False),
        sa.Column("purchase_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("purchased_at", sa.Date(), nullable=False),
        sa.Column("status", asset_status, nullable=False, server_default="in_use"),
        sa.Column("finance_transaction_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("notes", sa.String(length=512), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["finance_transaction_id"],
            ["finance_transactions.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("finance_transaction_id", name="uq_company_asset_finance_tx"),
    )

    op.create_table(
        "allowance_payments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("employee_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("paid_at", sa.Date(), nullable=False),
        sa.Column("note", sa.String(length=512), nullable=True),
        sa.Column("finance_transaction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["employee_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["finance_transaction_id"],
            ["finance_transactions.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("finance_transaction_id", name="uq_allowance_finance_tx"),
    )

    categories = sa.table(
        "finance_categories",
        sa.column("id", postgresql.UUID),
        sa.column("direction", sa.String),
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("is_active", sa.Boolean),
    )
    op.bulk_insert(
        categories,
        [
            {
                "id": "11111111-1111-4111-8111-111111111101",
                "direction": "in",
                "code": "assignment_receipt",
                "name": "과제 수금",
                "is_active": True,
            },
            {
                "id": "11111111-1111-4111-8111-111111111102",
                "direction": "in",
                "code": "other_income",
                "name": "기타 수입",
                "is_active": True,
            },
            {
                "id": "11111111-1111-4111-8111-111111111201",
                "direction": "out",
                "code": "allowance",
                "name": "직원 수당",
                "is_active": True,
            },
            {
                "id": "11111111-1111-4111-8111-111111111202",
                "direction": "out",
                "code": "asset_purchase",
                "name": "자산·비품 구매",
                "is_active": True,
            },
            {
                "id": "11111111-1111-4111-8111-111111111203",
                "direction": "out",
                "code": "other_expense",
                "name": "기타 지출",
                "is_active": True,
            },
        ],
    )


def downgrade() -> None:
    op.drop_table("allowance_payments")
    op.drop_table("company_assets")
    op.drop_table("finance_audit_events")
    op.drop_table("finance_transaction_revisions")
    op.drop_index("ix_finance_transactions_direction", table_name="finance_transactions")
    op.drop_index("ix_finance_transactions_date", table_name="finance_transactions")
    op.drop_table("finance_transactions")
    op.drop_table("finance_counterparties")
    op.drop_table("finance_categories")
