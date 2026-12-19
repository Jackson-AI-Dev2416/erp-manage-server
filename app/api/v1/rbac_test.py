from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import MfaCompleteUser, OrgAdminUser, SuperAdminUser
from app.core.config import Settings, get_settings
from app.models.user import UserRole

router = APIRouter(prefix="/rbac-test", tags=["rbac-test"])


def _ensure_enabled(settings: Settings) -> None:
    if not settings.effective_rbac_test_routes():
        raise HTTPException(status_code=404, detail="Not found")


@router.get("/admin-probe")
def admin_probe(
    user: MfaCompleteUser,
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    _ensure_enabled(settings)
    if user.role not in (UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN):
        raise HTTPException(status_code=403, detail="Forbidden")
    return {"ok": "true", "role": user.role.value}


@router.get("/employee-admin-probe")
def employee_admin_probe(
    user: MfaCompleteUser,
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    _ensure_enabled(settings)
    if user.role not in (UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN):
        raise HTTPException(status_code=403, detail="Forbidden")
    return {"ok": "true", "role": user.role.value}


@router.get("/finance-probe")
def finance_probe(
    user: SuperAdminUser,
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    _ensure_enabled(settings)
    return {"ok": "true", "scope": "finance"}


@router.get("/employee-self-probe")
def employee_self_probe(
    user: MfaCompleteUser,
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    _ensure_enabled(settings)
    return {"ok": "true", "user_id": str(user.id)}


@router.get("/employee-other-probe/{other_user_id}")
def employee_other_probe(
    other_user_id: str,
    user: MfaCompleteUser,
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    _ensure_enabled(settings)
    if user.role == UserRole.EMPLOYEE and other_user_id != str(user.id):
        raise HTTPException(status_code=403, detail="Forbidden")
    return {"ok": "true", "other_user_id": other_user_id}


@router.post("/users-mutation-probe")
def users_mutation_probe(
    user: OrgAdminUser,
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    _ensure_enabled(settings)
    return {"allowed": True}
