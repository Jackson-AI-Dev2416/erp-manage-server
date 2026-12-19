"""USD/RUB currency on finance and assignments

Revision ID: 20260320_0013
Revises: 20260320_0012
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260320_0013"
down_revision: Union[str, None] = "20260320_0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_FX = "100"


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.String(length=512), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("key"),
    )
    op.execute(
        sa.text(
            "INSERT INTO app_settings (key, value) VALUES ('default_fx_rub_per_usd', :v)"
        ).bindparams(v=DEFAULT_FX)
    )

    op.add_column(
        "finance_transactions",
        sa.Column("input_currency", sa.String(length=3), server_default="usd", nullable=False),
    )
    op.add_column(
        "finance_transactions",
        sa.Column("input_amount", sa.Numeric(18, 4), nullable=True),
    )
    op.add_column(
        "finance_transactions",
        sa.Column("fx_rub_per_usd", sa.Numeric(18, 6), nullable=True),
    )
    op.add_column(
        "finance_transactions",
        sa.Column("amount_usd", sa.Numeric(18, 2), nullable=True),
    )
    op.add_column(
        "finance_transactions",
        sa.Column("amount_rub", sa.Numeric(18, 0), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE finance_transactions SET
              input_currency = 'usd',
              input_amount = total_amount,
              fx_rub_per_usd = CAST(:fx AS numeric),
              amount_usd = total_amount,
              amount_rub = CEILING(total_amount * CAST(:fx AS numeric))
            """
        ).bindparams(fx=DEFAULT_FX)
    )
    op.alter_column("finance_transactions", "input_amount", nullable=False)
    op.alter_column("finance_transactions", "fx_rub_per_usd", nullable=False)
    op.alter_column("finance_transactions", "amount_usd", nullable=False)
    op.alter_column("finance_transactions", "amount_rub", nullable=False)

    op.alter_column("assignments", "amount_krw", new_column_name="amount_usd")
    op.alter_column("assignment_receipt_claims", "amount_krw", new_column_name="amount_usd")

    op.add_column(
        "assignment_receipt_claims",
        sa.Column("input_currency", sa.String(length=3), server_default="usd", nullable=False),
    )
    op.add_column(
        "assignment_receipt_claims",
        sa.Column("input_amount", sa.Numeric(18, 4), nullable=True),
    )
    op.add_column(
        "assignment_receipt_claims",
        sa.Column("fx_rub_per_usd", sa.Numeric(18, 6), nullable=True),
    )
    op.add_column(
        "assignment_receipt_claims",
        sa.Column("amount_rub", sa.Numeric(18, 0), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE assignment_receipt_claims SET
              input_currency = 'usd',
              input_amount = amount_usd,
              fx_rub_per_usd = CAST(:fx AS numeric),
              amount_rub = CEILING(amount_usd * CAST(:fx AS numeric))
            """
        ).bindparams(fx=DEFAULT_FX)
    )
    op.alter_column("assignment_receipt_claims", "input_amount", nullable=False)
    op.alter_column("assignment_receipt_claims", "fx_rub_per_usd", nullable=False)
    op.alter_column("assignment_receipt_claims", "amount_rub", nullable=False)


def downgrade() -> None:
    op.drop_column("assignment_receipt_claims", "amount_rub")
    op.drop_column("assignment_receipt_claims", "fx_rub_per_usd")
    op.drop_column("assignment_receipt_claims", "input_amount")
    op.drop_column("assignment_receipt_claims", "input_currency")
    op.alter_column("assignment_receipt_claims", "amount_usd", new_column_name="amount_krw")

    op.alter_column("assignments", "amount_usd", new_column_name="amount_krw")

    op.drop_column("finance_transactions", "amount_rub")
    op.drop_column("finance_transactions", "amount_usd")
    op.drop_column("finance_transactions", "fx_rub_per_usd")
    op.drop_column("finance_transactions", "input_amount")
    op.drop_column("finance_transactions", "input_currency")

    op.drop_table("app_settings")
