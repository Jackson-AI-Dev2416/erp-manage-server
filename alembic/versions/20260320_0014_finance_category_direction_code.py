"""finance category unique per direction + numeric code

Revision ID: 20260320_0014
Revises: 20260320_0013
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20260320_0014"
down_revision: Union[str, None] = "20260320_0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("finance_categories_code_key", "finance_categories", type_="unique")
    op.create_unique_constraint(
        "uq_finance_category_direction_code",
        "finance_categories",
        ["direction", "code"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_finance_category_direction_code", "finance_categories", type_="unique")
    op.create_unique_constraint("finance_categories_code_key", "finance_categories", ["code"])
