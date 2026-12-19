import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class ScreenCapturePolicyResponse(BaseModel):
    interval_seconds: int
    retention_days: int
    capture_enabled: bool = True


class ScreenCaptureUserEnabledUpdate(BaseModel):
    enabled: bool


class ScreenCaptureSettingsUpdate(BaseModel):
    interval_seconds: int = Field(ge=5, le=3600)
    retention_days: int = Field(ge=1, le=365)


class ScreenCaptureDeleteRequest(BaseModel):
    ids: list[uuid.UUID]
