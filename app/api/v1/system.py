from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import OrgAdminUser, verify_csrf
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.modules.system.company_timezone import list_common_timezones
from app.modules.system.repository import SystemRepository
from app.modules.system.service import SystemService
from app.schemas.system_time import (
    CompanyTimezoneResponse,
    CompanyTimezoneUpdate,
    SystemTimeResponse,
    TimezoneListResponse,
)

router = APIRouter(prefix="/system", tags=["system"])


def get_system_service(
    settings: Settings = Depends(get_settings),
) -> SystemService:
    return SystemService(settings, SystemRepository())


@router.get("/time", response_model=SystemTimeResponse)
def get_system_time(
    db: Session = Depends(get_db),
    service: SystemService = Depends(get_system_service),
) -> SystemTimeResponse:
    return SystemTimeResponse(**service.server_time(db))


@router.get("/timezones", response_model=TimezoneListResponse)
def list_timezones(
    actor: OrgAdminUser,
) -> TimezoneListResponse:
    return TimezoneListResponse(timezones=list_common_timezones())


@router.get("/company-timezone", response_model=CompanyTimezoneResponse)
def get_company_timezone_setting(
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    service: SystemService = Depends(get_system_service),
) -> CompanyTimezoneResponse:
    t = service.server_time(db)
    return CompanyTimezoneResponse(company_timezone=t["company_timezone"])


@router.patch(
    "/company-timezone",
    response_model=CompanyTimezoneResponse,
    dependencies=[Depends(verify_csrf)],
)
def set_company_timezone_setting(
    body: CompanyTimezoneUpdate,
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    service: SystemService = Depends(get_system_service),
) -> CompanyTimezoneResponse:
    return CompanyTimezoneResponse(**service.update_company_timezone(db, body.company_timezone))
