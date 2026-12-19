"""chat client-side hide (server retains for admin)

Revision ID: 20260320_0019
"""

from alembic import op
import sqlalchemy as sa

revision = "20260320_0019"
down_revision = "20260320_0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "chat_rooms",
        sa.Column("client_history_cleared_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "chat_messages",
        sa.Column("hidden_from_clients_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("chat_messages", "hidden_from_clients_at")
    op.drop_column("chat_rooms", "client_history_cleared_at")
