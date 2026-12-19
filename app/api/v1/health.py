from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.modules.system.repository import SystemRepository
from app.modules.system.service import SystemService
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


def get_system_service(
    settings: Settings = Depends(get_settings),
) -> SystemService:
    return SystemService(settings, SystemRepository())


@router.get("/health", response_model=HealthResponse)
def get_health(
    db: Session = Depends(get_db),
    service: SystemService = Depends(get_system_service),
) -> HealthResponse:
    payload = service.health_status(db_session=db)
    return HealthResponse(**payload)
