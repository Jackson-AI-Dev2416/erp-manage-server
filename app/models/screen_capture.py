import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

SCREEN_CAPTURE_INTERVAL_KEY = "screen_capture_interval_seconds"
SCREEN_CAPTURE_RETENTION_KEY = "screen_capture_retention_days"
DEFAULT_INTERVAL_SECONDS = 20
DEFAULT_RETENTION_DAYS = 30
MIN_INTERVAL_SECONDS = 5
MAX_INTERVAL_SECONDS = 3600
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 365


class ScreenCapture(Base):
    __tablename__ = "screen_captures"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    monitor_index: Mapped[int] = mapped_column(Integer, nullable=False)
    monitor_count: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    thumb_path: Mapped[str] = mapped_column(String(512), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
