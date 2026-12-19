import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import MfaCompleteUser, get_client_ip_dep, verify_csrf
from app.core.database import get_db
from app.modules.calendar.service import CalendarService

router = APIRouter(prefix="/calendar", tags=["calendar"])


def get_calendar_service() -> CalendarService:
    return CalendarService()


@router.get("/events")
def list_events(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: CalendarService = Depends(get_calendar_service),
    from_ts: datetime = Query(alias="from"),
    to_ts: datetime = Query(alias="to"),
    event_type: str | None = Query(default=None),
    q: str | None = Query(default=None),
) -> list[dict]:
    return svc.list_occurrences(db, actor, from_ts, to_ts, event_type, q)


@router.get("/events/{event_id}")
def get_event(
    event_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: CalendarService = Depends(get_calendar_service),
) -> dict:
    return svc.get_event(db, actor, event_id)


@router.get("/summary")
def calendar_summary(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: CalendarService = Depends(get_calendar_service),
) -> dict:
    return svc.today_and_upcoming(db, actor)


@router.post("/events", dependencies=[Depends(verify_csrf)])
def create_event(
    body: dict,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: CalendarService = Depends(get_calendar_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.create(db, actor, body, ip)


@router.patch("/events/{event_id}", dependencies=[Depends(verify_csrf)])
def update_event(
    event_id: uuid.UUID,
    body: dict,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: CalendarService = Depends(get_calendar_service),
    ip: str = Depends(get_client_ip_dep),
    version: int | None = Query(default=None),
) -> dict:
    return svc.update(db, actor, event_id, body, version, ip)


@router.post("/events/{event_id}/cancel", dependencies=[Depends(verify_csrf)])
def cancel_event(
    event_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: CalendarService = Depends(get_calendar_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.cancel(db, actor, event_id, ip)


@router.post("/events/{event_id}/exceptions", dependencies=[Depends(verify_csrf)])
def add_exception(
    event_id: uuid.UUID,
    body: dict,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: CalendarService = Depends(get_calendar_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    occ = datetime.fromisoformat(body["occurrence_starts_at"].replace("Z", "+00:00"))
    return svc.exception(db, actor, event_id, occ, body, ip)
