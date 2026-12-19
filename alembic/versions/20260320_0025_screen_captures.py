"""screen captures supervision

Revision ID: 20260320_0025
Revises: 20260320_0024
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260320_0025"
down_revision = "20260320_0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "screen_captures",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("monitor_index", sa.Integer(), nullable=False),
        sa.Column("monitor_count", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("file_path", sa.String(512), nullable=False),
        sa.Column("thumb_path", sa.String(512), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index(
        "ix_screen_captures_user_captured_at",
        "screen_captures",
        ["user_id", "captured_at"],
    )
    op.execute(
        sa.text(
            "INSERT INTO app_settings (key, value) VALUES "
            "('screen_capture_interval_seconds', '20'), "
            "('screen_capture_retention_days', '30') "
            "ON CONFLICT (key) DO NOTHING"
        )
    )


def downgrade() -> None:
    op.drop_index("ix_screen_captures_user_captured_at", table_name="screen_captures")
    op.drop_table("screen_captures")
    op.execute(
        sa.text(
            "DELETE FROM app_settings WHERE key IN "
            "('screen_capture_interval_seconds', 'screen_capture_retention_days')"
        )
    )
