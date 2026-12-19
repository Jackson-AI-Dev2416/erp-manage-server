import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import MfaCompleteUser, verify_csrf
from app.core.database import get_db
from app.modules.notifications.service import NotificationService

router = APIRouter(prefix="/notifications", tags=["notifications"])


def get_notification_service() -> NotificationService:
    return NotificationService()


@router.get("")
def list_notifications(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: NotificationService = Depends(get_notification_service),
    after_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    unread_only: bool = Query(default=False),
) -> list[dict]:
    return svc.list_notifications(db, actor, after_id, limit, unread_only)


@router.get("/unread-count")
def unread_count(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: NotificationService = Depends(get_notification_service),
) -> dict:
    return {"count": svc.unread_count(db, actor)}


@router.get("/sync")
def sync_notifications(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: NotificationService = Depends(get_notification_service),
    since: datetime = Query(),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[dict]:
    return svc.sync_since(db, actor, since, limit)


@router.post("/{notification_id}/read", dependencies=[Depends(verify_csrf)])
def mark_read(
    notification_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: NotificationService = Depends(get_notification_service),
) -> dict:
    svc.mark_read(db, actor, notification_id)
    return {"ok": True}


@router.post("/read-all", dependencies=[Depends(verify_csrf)])
def mark_all_read(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: NotificationService = Depends(get_notification_service),
) -> dict:
    return {"marked": svc.mark_all_read(db, actor)}
