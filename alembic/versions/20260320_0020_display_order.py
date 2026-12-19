"""employee display_order and counterparty sort_order

Revision ID: 20260320_0020
"""

from alembic import op
import sqlalchemy as sa

revision = "20260320_0020"
down_revision = "20260320_0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "employee_profiles",
        sa.Column("display_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "finance_counterparties",
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.execute(
        """
        UPDATE employee_profiles ep
        SET display_order = sub.rn
        FROM (
            SELECT id, row_number() OVER (ORDER BY created_at, id) AS rn
            FROM employee_profiles
        ) sub
        WHERE ep.id = sub.id
        """
    )
    op.execute(
        """
        UPDATE finance_counterparties cp
        SET sort_order = sub.rn
        FROM (
            SELECT id, row_number() OVER (ORDER BY name, id) AS rn
            FROM finance_counterparties
            WHERE linked_user_id IS NULL AND type = 'general'
        ) sub
        WHERE cp.id = sub.id
        """
    )


def downgrade() -> None:
    op.drop_column("finance_counterparties", "sort_order")
    op.drop_column("employee_profiles", "display_order")
