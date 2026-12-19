"""chat message edited_at

Revision ID: 20260320_0024
Revises: 20260320_0023
"""

from alembic import op
import sqlalchemy as sa

revision = "20260320_0024"
down_revision = "20260320_0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "chat_messages",
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("chat_messages", "edited_at")
