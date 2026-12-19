import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import MfaCompleteUser, verify_csrf
from app.core.database import get_db
from app.modules.announcements.service import AnnouncementService

router = APIRouter(prefix="/announcements", tags=["announcements"])


def get_announcement_service() -> AnnouncementService:
    return AnnouncementService()


@router.get("")
def list_announcements(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AnnouncementService = Depends(get_announcement_service),
    q: str | None = Query(default=None),
) -> list[dict]:
    return svc.list_announcements(db, actor, q)


@router.get("/{announcement_id}")
def get_announcement(
    announcement_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AnnouncementService = Depends(get_announcement_service),
) -> dict:
    return svc.get(db, actor, announcement_id)


@router.post("", dependencies=[Depends(verify_csrf)])
def create_announcement(
    body: dict,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AnnouncementService = Depends(get_announcement_service),
) -> dict:
    return svc.create(db, actor, body)


@router.patch("/{announcement_id}", dependencies=[Depends(verify_csrf)])
def update_announcement(
    announcement_id: uuid.UUID,
    body: dict,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AnnouncementService = Depends(get_announcement_service),
) -> dict:
    return svc.update(db, actor, announcement_id, body)


@router.post("/{announcement_id}/publish", dependencies=[Depends(verify_csrf)])
def publish_announcement(
    announcement_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AnnouncementService = Depends(get_announcement_service),
) -> dict:
    return svc.publish(db, actor, announcement_id)


@router.post("/{announcement_id}/archive", dependencies=[Depends(verify_csrf)])
def archive_announcement(
    announcement_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AnnouncementService = Depends(get_announcement_service),
) -> dict:
    return svc.archive(db, actor, announcement_id)


@router.post("/{announcement_id}/read", dependencies=[Depends(verify_csrf)])
def read_announcement(
    announcement_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AnnouncementService = Depends(get_announcement_service),
) -> dict:
    svc.mark_read(db, actor, announcement_id)
    return {"ok": True}


@router.get("/{announcement_id}/revisions")
def announcement_revisions(
    announcement_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AnnouncementService = Depends(get_announcement_service),
) -> list[dict]:
    return svc.revisions(db, actor, announcement_id)
