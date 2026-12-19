"""chat file transfer bundles: caption, manifest, pause, delivery, no expiry

Revision ID: 20260320_0022
"""

from alembic import op
import sqlalchemy as sa

revision = "20260320_0022"
down_revision = "20260320_0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("chat_file_transfers", "expires_at", nullable=True)
    op.add_column("chat_file_transfers", sa.Column("caption", sa.Text(), nullable=True))
    op.add_column(
        "chat_file_transfers",
        sa.Column("item_count", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "chat_file_transfers",
        sa.Column("is_folder", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("chat_file_transfers", sa.Column("manifest_json", sa.Text(), nullable=True))
    op.add_column(
        "chat_file_transfer_recipients",
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "chat_file_transfer_recipients",
        sa.Column("bytes_done", sa.BigInteger(), nullable=False, server_default="0"),
    )
    # Existing transfers never expire anymore; re-open ones that were expired by the old TTL.
    op.execute(
        "UPDATE chat_file_transfers SET status = 'pending', expires_at = NULL "
        "WHERE status = 'expired'"
    )
    op.execute("UPDATE chat_file_transfers SET expires_at = NULL")


def downgrade() -> None:
    op.drop_column("chat_file_transfer_recipients", "bytes_done")
    op.drop_column("chat_file_transfer_recipients", "delivered_at")
    op.drop_column("chat_file_transfers", "manifest_json")
    op.drop_column("chat_file_transfers", "is_folder")
    op.drop_column("chat_file_transfers", "item_count")
    op.drop_column("chat_file_transfers", "caption")
    op.execute("UPDATE chat_file_transfers SET expires_at = created_at WHERE expires_at IS NULL")
    op.alter_column("chat_file_transfers", "expires_at", nullable=False)
