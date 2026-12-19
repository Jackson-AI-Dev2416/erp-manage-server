import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import SuperAdminUser, verify_csrf
from app.core.database import get_db
from app.modules.screen_capture.service import ScreenCaptureService
from app.schemas.screen_capture import (
    ScreenCaptureDeleteRequest,
    ScreenCaptureSettingsUpdate,
    ScreenCaptureUserEnabledUpdate,
)

router = APIRouter(prefix="/admin/screen-captures", tags=["admin-screen-captures"])


def get_service() -> ScreenCaptureService:
    return ScreenCaptureService()


@router.get("/settings")
def get_settings(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: ScreenCaptureService = Depends(get_service),
) -> dict:
    return svc.get_admin_settings(db, actor)


@router.put("/settings", dependencies=[Depends(verify_csrf)])
def update_settings(
    body: ScreenCaptureSettingsUpdate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: ScreenCaptureService = Depends(get_service),
) -> dict:
    return svc.update_admin_settings(
        db,
        actor,
        interval_seconds=body.interval_seconds,
        retention_days=body.retention_days,
    )


@router.get("/users")
def list_users(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: ScreenCaptureService = Depends(get_service),
) -> list[dict]:
    return svc.list_users(db, actor)


@router.patch("/users/{user_id}/capture-enabled", dependencies=[Depends(verify_csrf)])
def set_user_capture_enabled(
    user_id: uuid.UUID,
    body: ScreenCaptureUserEnabledUpdate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: ScreenCaptureService = Depends(get_service),
) -> dict:
    return svc.set_user_capture_enabled(db, actor, user_id, enabled=body.enabled)


@router.get("")
def list_captures(
    actor: SuperAdminUser,
    user_id: uuid.UUID = Query(...),
    before: datetime | None = Query(None),
    from_date: date | None = Query(None, alias="from"),
    to_date: date | None = Query(None, alias="to"),
    limit: int = Query(36, ge=1, le=120),
    db: Session = Depends(get_db),
    svc: ScreenCaptureService = Depends(get_service),
) -> list[dict]:
    return svc.list_captures(
        db,
        actor,
        user_id=user_id,
        before=before,
        from_date=from_date,
        to_date=to_date,
        limit=limit,
    )


@router.get("/{capture_id}/file")
def get_file(
    capture_id: uuid.UUID,
    actor: SuperAdminUser,
    variant: str = Query("thumb", pattern="^(thumb|full)$"),
    db: Session = Depends(get_db),
    svc: ScreenCaptureService = Depends(get_service),
) -> FileResponse:
    path, filename = svc.resolve_file_path(db, actor, capture_id, variant=variant)
    return FileResponse(path, media_type="image/jpeg", filename=filename)


@router.delete("", dependencies=[Depends(verify_csrf)])
def delete_captures(
    body: ScreenCaptureDeleteRequest,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: ScreenCaptureService = Depends(get_service),
) -> dict:
    return svc.delete_ids(db, actor, body.ids)


@router.delete("/by-user/{user_id}", dependencies=[Depends(verify_csrf)])
def delete_all_for_user(
    user_id: uuid.UUID,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: ScreenCaptureService = Depends(get_service),
) -> dict:
    return svc.delete_all_for_user(db, actor, user_id)
