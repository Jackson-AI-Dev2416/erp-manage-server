from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = Field(examples=["ok", "degraded"])
    database: str = Field(examples=["connected", "disconnected"])
    phase: str = "1-A"
