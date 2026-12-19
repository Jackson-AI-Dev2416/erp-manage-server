"""finance transaction detail fields and pending_confirm

Revision ID: 20260320_0008
Revises: 20260320_0007
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260320_0008"
down_revision: Union[str, None] = "20260320_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "finance_transactions",
        sa.Column("indicator", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "finance_transactions",
        sa.Column("unit_price", sa.Numeric(18, 2), nullable=True),
    )
    op.add_column(
        "finance_transactions",
        sa.Column("quantity", sa.Numeric(18, 4), nullable=True),
    )
    op.add_column(
        "finance_transactions",
        sa.Column("asset_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_finance_transactions_asset_id",
        "finance_transactions",
        "company_assets",
        ["asset_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_finance_transactions_asset_id", "finance_transactions", type_="foreignkey")
    op.drop_column("finance_transactions", "asset_id")
    op.drop_column("finance_transactions", "quantity")
    op.drop_column("finance_transactions", "unit_price")
    op.drop_column("finance_transactions", "indicator")
