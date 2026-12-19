import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import MfaCompleteUser, get_client_ip_dep, verify_csrf
from app.core.database import get_db
from app.modules.employees.service import EmployeeProfileService
from app.schemas.employees import (
    AccountCandidate,
    EmployeeNextDisplayOrderResponse,
    EmployeeProfileCreate,
    EmployeeProfileResponse,
    EmployeeProfileUpdate,
)

router = APIRouter(prefix="/employees/profiles", tags=["employees"])


def get_employee_service() -> EmployeeProfileService:
    return EmployeeProfileService()


@router.get("/account-candidates", response_model=list[AccountCandidate])
def list_account_candidates(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: EmployeeProfileService = Depends(get_employee_service),
) -> list[AccountCandidate]:
    return svc.list_account_candidates(db, actor)


@router.get("/export")
def export_profiles(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: EmployeeProfileService = Depends(get_employee_service),
    ip: str = Depends(get_client_ip_dep),
    q: str | None = Query(default=None, max_length=128),
    is_active: bool | None = Query(default=None),
) -> Response:
    data = svc.export_excel(db, actor, q, is_active, ip)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="ts3-employees.xlsx"'},
    )


@router.get("", response_model=list[EmployeeProfileResponse])
def list_profiles(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: EmployeeProfileService = Depends(get_employee_service),
    ip: str = Depends(get_client_ip_dep),
    q: str | None = Query(default=None, max_length=128),
    is_active: bool | None = Query(default=None),
    sort: str = Query(
        default="display_order",
        pattern="^(display_name|hire_date|updated_at|login_id|display_order)$",
    ),
    order: str = Query(default="asc", pattern="^(asc|desc)$"),
) -> list[EmployeeProfileResponse]:
    return svc.list_profiles(db, actor, q, is_active, sort, order, ip)


@router.get("/next-display-order", response_model=EmployeeNextDisplayOrderResponse)
def next_display_order(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: EmployeeProfileService = Depends(get_employee_service),
) -> EmployeeNextDisplayOrderResponse:
    return svc.next_display_order(db, actor)


@router.get("/me", response_model=EmployeeProfileResponse)
def get_my_profile(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: EmployeeProfileService = Depends(get_employee_service),
    ip: str = Depends(get_client_ip_dep),
) -> EmployeeProfileResponse:
    return svc.get_profile_for_user(db, actor, actor.id, ip)


@router.get("/{user_id}", response_model=EmployeeProfileResponse)
def get_profile(
    user_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: EmployeeProfileService = Depends(get_employee_service),
    ip: str = Depends(get_client_ip_dep),
) -> EmployeeProfileResponse:
    return svc.get_profile_for_user(db, actor, user_id, ip)


@router.post("", response_model=EmployeeProfileResponse, status_code=201)
def create_profile(
    body: EmployeeProfileCreate,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
    svc: EmployeeProfileService = Depends(get_employee_service),
    ip: str = Depends(get_client_ip_dep),
) -> EmployeeProfileResponse:
    return svc.create_profile(db, actor, body, ip)


@router.delete("/{user_id}", status_code=204)
def delete_profile(
    user_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
    svc: EmployeeProfileService = Depends(get_employee_service),
    ip: str = Depends(get_client_ip_dep),
) -> None:
    svc.delete_profile(db, actor, user_id, ip)


@router.patch("/{user_id}", response_model=EmployeeProfileResponse)
def update_profile(
    user_id: uuid.UUID,
    body: EmployeeProfileUpdate,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
    svc: EmployeeProfileService = Depends(get_employee_service),
    ip: str = Depends(get_client_ip_dep),
) -> EmployeeProfileResponse:
    return svc.update_profile(db, actor, user_id, body, ip)
