"""assignment actual_end_date

Revision ID: 20260320_0017
Revises: 20260320_0016
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260320_0017"
down_revision: Union[str, None] = "20260320_0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "assignments",
        sa.Column("actual_end_date", sa.Date(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("assignments", "actual_end_date")
