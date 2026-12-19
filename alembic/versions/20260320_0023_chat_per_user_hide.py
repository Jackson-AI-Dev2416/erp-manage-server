"""Per-user chat hide and history clear.

Revision ID: 20260320_0023
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260320_0023"
down_revision = "20260320_0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "chat_room_members",
        sa.Column("history_cleared_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "chat_message_user_hides",
        sa.Column("message_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "hidden_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["message_id"], ["chat_messages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("message_id", "user_id"),
    )
    op.create_table(
        "chat_file_transfer_user_hides",
        sa.Column("transfer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "hidden_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["transfer_id"], ["chat_file_transfers.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("transfer_id", "user_id"),
    )


def downgrade() -> None:
    op.drop_table("chat_file_transfer_user_hides")
    op.drop_table("chat_message_user_hides")
    op.drop_column("chat_room_members", "history_cleared_at")
