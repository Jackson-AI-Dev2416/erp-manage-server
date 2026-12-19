import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.calendar import (
    CalendarAuditEvent,
    CalendarEvent,
    CalendarEventException,
    CalendarEventParticipant,
    CalendarExceptionType,
    RecurrenceFreq,
)
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository
from app.modules.calendar.recurrence import expand_occurrences
from app.modules.calendar.reminder_planner import CalendarReminderPlanner
from app.modules.calendar.repository import CalendarRepository
from app.modules.notifications.service import NotificationService


class CalendarService:
    def __init__(
        self,
        repository: CalendarRepository | None = None,
        users: AuthRepository | None = None,
        notifications: NotificationService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository or CalendarRepository()
        self._users = users or AuthRepository()
        self._notify = notifications or NotificationService()
        self._settings = settings or get_settings()
        self._reminder_planner = CalendarReminderPlanner(self._repo, self._settings)

    def _can_write(self, actor: User) -> bool:
        return actor.role in (UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN)

    def _audit(
        self,
        db: Session,
        event_id: uuid.UUID | None,
        actor: User | None,
        event_type: str,
        detail: str | None,
        ip: str | None,
    ) -> None:
        self._repo.add_audit(
            db,
            CalendarAuditEvent(
                event_id=event_id,
                actor_user_id=actor.id if actor else None,
                event_type=event_type,
                detail=detail,
                ip_address=ip,
            ),
        )

    def _parse_dt(self, value: datetime | str) -> datetime:
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def list_occurrences(
        self,
        db: Session,
        actor: User,
        range_start: datetime,
        range_end: datetime,
        event_type: str | None,
        q: str | None,
    ) -> list[dict]:
        rs = self._parse_dt(range_start)
        re = self._parse_dt(range_end)
        events = self._repo.list_events_in_range(db, rs, re, event_type, q)
        out: list[dict] = []
        for ev in events:
            if ev.series_root_id:
                continue
            excs = self._repo.list_exceptions(db, ev.id)
            for occ in expand_occurrences(ev, excs, rs, re):
                out.append(occ)
        out.sort(key=lambda x: x["starts_at"])
        return out

    def today_and_upcoming(self, db: Session, actor: User, days: int = 7) -> dict:
        tz = ZoneInfo(self._settings.company_timezone)
        now_local = datetime.now(tz)
        start = datetime.combine(now_local.date(), time.min, tzinfo=tz).astimezone(timezone.utc)
        end = (now_local + timedelta(days=days)).replace(
            hour=23, minute=59, second=59, microsecond=0
        ).astimezone(timezone.utc)
        occ = self.list_occurrences(db, actor, start, end, None, None)
        today_s = now_local.date().isoformat()
        today = [o for o in occ if o["starts_at"][:10] == today_s]
        upcoming = [o for o in occ if o["starts_at"][:10] != today_s]
        return {"today": today, "upcoming": upcoming}

    def create(self, db: Session, actor: User, data: dict, ip: str | None) -> dict:
        if not self._can_write(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        starts = self._parse_dt(data["starts_at"])
        ends = self._parse_dt(data["ends_at"])
        if ends < starts:
            raise HTTPException(status_code=400, detail="Invalid time range")
        freq = RecurrenceFreq(data.get("recurrence_freq", "none"))
        ev = CalendarEvent(
            title=data["title"],
            description=data.get("description"),
            location=data.get("location"),
            event_type=data.get("event_type", "general"),
            color=data.get("color", "#2563eb"),
            starts_at=starts,
            ends_at=ends,
            all_day=bool(data.get("all_day", False)),
            recurrence_freq=freq,
            recurrence_interval=int(data.get("recurrence_interval", 1)),
            recurrence_until=data.get("recurrence_until"),
            assignment_id=uuid.UUID(data["assignment_id"]) if data.get("assignment_id") else None,
            owner_user_id=uuid.UUID(data["owner_user_id"]) if data.get("owner_user_id") else None,
            created_by_user_id=actor.id,
        )
        self._repo.add_event(db, ev)
        for uid in data.get("participant_ids", []):
            self._repo.add_participant(
                db,
                CalendarEventParticipant(
                    event_id=ev.id, user_id=uuid.UUID(uid), role="participant"
                ),
            )
        if ev.owner_user_id:
            self._repo.add_participant(
                db,
                CalendarEventParticipant(event_id=ev.id, user_id=ev.owner_user_id, role="owner"),
            )
        self._audit(db, ev.id, actor, "calendar_created", ev.title, ip)
        self._notify_participants(db, ev, actor, "calendar_created", f"/calendar")
        self._reminder_planner.rebuild_for_event(db, ev.id, datetime.now(timezone.utc))
        db.commit()
        db.refresh(ev)
        return self._event_dict(db, ev)

    def update(
        self,
        db: Session,
        actor: User,
        event_id: uuid.UUID,
        data: dict,
        expected_version: int | None,
        ip: str | None,
    ) -> dict:
        if not self._can_write(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        ev = self._repo.get_event(db, event_id)
        if ev is None or ev.cancelled_at:
            raise HTTPException(status_code=404, detail="Not found")
        if expected_version is not None and ev.version != expected_version:
            raise HTTPException(status_code=409, detail="Version conflict")
        if "title" in data:
            ev.title = data["title"]
        if "description" in data:
            ev.description = data.get("description")
        if "location" in data:
            ev.location = data.get("location")
        if "starts_at" in data:
            ev.starts_at = self._parse_dt(data["starts_at"])
        if "ends_at" in data:
            ev.ends_at = self._parse_dt(data["ends_at"])
        if "all_day" in data:
            ev.all_day = bool(data["all_day"])
        if "event_type" in data:
            ev.event_type = data["event_type"]
        if "color" in data:
            ev.color = data["color"]
        ev.version += 1
        self._audit(db, ev.id, actor, "calendar_updated", None, ip)
        self._notify_participants(db, ev, actor, "calendar_updated", "/calendar")
        self._reminder_planner.rebuild_for_event(db, ev.id, datetime.now(timezone.utc))
        db.commit()
        db.refresh(ev)
        return self._event_dict(db, ev)

    def cancel(self, db: Session, actor: User, event_id: uuid.UUID, ip: str | None) -> dict:
        if not self._can_write(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        ev = self._repo.get_event(db, event_id)
        if ev is None:
            raise HTTPException(status_code=404, detail="Not found")
        ev.cancelled_at = datetime.now(timezone.utc)
        self._audit(db, ev.id, actor, "calendar_cancelled", None, ip)
        self._notify_participants(db, ev, actor, "calendar_cancelled", "/calendar")
        self._reminder_planner.invalidate_pending(db, ev.id)
        db.commit()
        return self._event_dict(db, ev)

    def exception(
        self,
        db: Session,
        actor: User,
        event_id: uuid.UUID,
        occurrence_starts_at: datetime,
        data: dict,
        ip: str | None,
    ) -> dict:
        if not self._can_write(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        ev = self._repo.get_event(db, event_id)
        if ev is None or ev.recurrence_freq == RecurrenceFreq.NONE:
            raise HTTPException(status_code=400, detail="Not a recurring event")
        ex_type = CalendarExceptionType(data.get("exception_type", "cancelled"))
        ex = CalendarEventException(
            series_event_id=ev.id,
            occurrence_starts_at=self._parse_dt(occurrence_starts_at),
            exception_type=ex_type,
            title=data.get("title"),
            description=data.get("description"),
            location=data.get("location"),
            starts_at=self._parse_dt(data["starts_at"]) if data.get("starts_at") else None,
            ends_at=self._parse_dt(data["ends_at"]) if data.get("ends_at") else None,
            all_day=data.get("all_day"),
        )
        self._repo.add_exception(db, ex)
        self._audit(db, ev.id, actor, "calendar_exception", ex_type.value, ip)
        self._reminder_planner.rebuild_for_event(db, ev.id, datetime.now(timezone.utc))
        db.commit()
        return {"ok": True}

    def get_event(self, db: Session, actor: User, event_id: uuid.UUID) -> dict:
        ev = self._repo.get_event(db, event_id)
        if ev is None:
            raise HTTPException(status_code=404, detail="Not found")
        return self._event_dict(db, ev)

    def sync_assignment_due(
        self, db: Session, actor: User, assignment_id: uuid.UUID, title: str, due: date | None
    ) -> None:
        if due is None:
            return
        if not self._can_write(actor):
            return
        tz = ZoneInfo(self._settings.company_timezone)
        start_local = datetime.combine(due, time(9, 0), tzinfo=tz)
        end_local = datetime.combine(due, time(10, 0), tzinfo=tz)
        existing = self._repo.get_by_assignment(db, assignment_id)
        if existing:
            existing.title = f"과제 마감: {title}"
            existing.starts_at = start_local.astimezone(timezone.utc)
            existing.ends_at = end_local.astimezone(timezone.utc)
            existing.event_type = "assignment_due"
            existing.color = "#dc2626"
            self._reminder_planner.rebuild_for_event(
                db, existing.id, datetime.now(timezone.utc)
            )
            return
        ev = CalendarEvent(
            title=f"과제 마감: {title}",
            description="과제 마감일",
            event_type="assignment_due",
            color="#dc2626",
            starts_at=start_local.astimezone(timezone.utc),
            ends_at=end_local.astimezone(timezone.utc),
            all_day=False,
            assignment_id=assignment_id,
            created_by_user_id=actor.id,
        )
        self._repo.add_event(db, ev)
        self._reminder_planner.rebuild_for_event(db, ev.id, datetime.now(timezone.utc))

    def _notify_participants(
        self, db: Session, ev: CalendarEvent, actor: User, ntype: str, link: str
    ) -> None:
        parts = self._repo.list_participants(db, ev.id)
        for p in parts:
            if p.user_id == actor.id:
                continue
            self._notify.emit(
                db,
                user_id=p.user_id,
                notification_type=ntype,
                title="일정 알림",
                body=ev.title[:500],
                link_path=link,
                dedupe_key=f"{ntype}:{ev.id}:{p.user_id}:{ev.version}",
            )

    def _event_dict(self, db: Session, ev: CalendarEvent) -> dict:
        parts = [
            {"user_id": str(p.user_id), "role": p.role}
            for p in self._repo.list_participants(db, ev.id)
        ]
        return {
            "id": str(ev.id),
            "title": ev.title,
            "description": ev.description,
            "location": ev.location,
            "event_type": ev.event_type,
            "color": ev.color,
            "starts_at": ev.starts_at.isoformat(),
            "ends_at": ev.ends_at.isoformat(),
            "all_day": ev.all_day,
            "recurrence_freq": ev.recurrence_freq.value,
            "recurrence_interval": ev.recurrence_interval,
            "recurrence_until": ev.recurrence_until.isoformat() if ev.recurrence_until else None,
            "assignment_id": str(ev.assignment_id) if ev.assignment_id else None,
            "owner_user_id": str(ev.owner_user_id) if ev.owner_user_id else None,
            "cancelled_at": ev.cancelled_at.isoformat() if ev.cancelled_at else None,
            "version": ev.version,
            "participants": parts,
        }

    def events_for_assignment(self, db: Session, actor: User, assignment_id: uuid.UUID) -> list[dict]:
        from app.modules.assignments.repository import AssignmentRepository

        assignment = AssignmentRepository().get_by_id(db, assignment_id)
        if assignment is None:
            raise HTTPException(status_code=404, detail="Assignment not found")
        if actor.role == UserRole.EMPLOYEE and assignment.owner_user_id != actor.id:
            raise HTTPException(status_code=403, detail="Forbidden")
        ev = self._repo.get_by_assignment(db, assignment_id)
        if ev is None:
            return []
        return [self._event_dict(db, ev)]
