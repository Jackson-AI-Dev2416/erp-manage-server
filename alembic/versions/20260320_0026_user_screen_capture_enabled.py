"""per-user screen capture enable flag

Revision ID: 20260320_0026
Revises: 20260320_0025
"""

import sqlalchemy as sa
from alembic import op

revision = "20260320_0026"
down_revision = "20260320_0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "screen_capture_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )
    op.alter_column("users", "screen_capture_enabled", server_default=None)


def downgrade() -> None:
    op.drop_column("users", "screen_capture_enabled")
