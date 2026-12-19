import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.calendar import CalendarEvent
from app.models.scheduler import CalendarReminderDelivery, ReminderDeliveryStatus
from app.modules.calendar.recurrence import expand_occurrences
from app.modules.calendar.repository import CalendarRepository


class CalendarReminderPlanner:
    def __init__(
        self,
        repository: CalendarRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository or CalendarRepository()
        self._settings = settings or get_settings()

    def _offsets(self) -> list[int]:
        raw = getattr(self._settings, "calendar_reminder_offsets_minutes", "30,10")
        return [int(x.strip()) for x in str(raw).split(",") if x.strip()]

    def _horizon_days(self) -> int:
        return int(getattr(self._settings, "calendar_reminder_horizon_days", 14))

    def invalidate_pending(self, db: Session, series_event_id: uuid.UUID) -> None:
        db.execute(
            update(CalendarReminderDelivery)
            .where(
                CalendarReminderDelivery.series_event_id == series_event_id,
                CalendarReminderDelivery.status == ReminderDeliveryStatus.PENDING,
            )
            .values(status=ReminderDeliveryStatus.SKIPPED, last_error="replan")
        )

    def rebuild_for_event(self, db: Session, series_event_id: uuid.UUID, now: datetime) -> int:
        now = now.astimezone(timezone.utc)
        self.invalidate_pending(db, series_event_id)
        ev = self._repo.get_event(db, series_event_id)
        if ev is None or ev.cancelled_at:
            return 0
        participants = [p.user_id for p in self._repo.list_participants(db, ev.id)]
        if not participants:
            return 0
        horizon_end = now + timedelta(days=self._horizon_days())
        excs = self._repo.list_exceptions(db, ev.id)
        created = 0
        for occ in expand_occurrences(ev, excs, now, horizon_end):
            occ_key = datetime.fromisoformat(
                occ["occurrence_starts_at"].replace("Z", "+00:00")
            )
            if occ_key.tzinfo is None:
                occ_key = occ_key.replace(tzinfo=timezone.utc)
            start = datetime.fromisoformat(occ["starts_at"].replace("Z", "+00:00"))
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            for minutes in self._offsets():
                due_at = start - timedelta(minutes=minutes)
                if due_at < now:
                    continue
                for uid in participants:
                    existing = db.scalars(
                        select(CalendarReminderDelivery).where(
                            CalendarReminderDelivery.series_event_id == ev.id,
                            CalendarReminderDelivery.occurrence_starts_at == occ_key,
                            CalendarReminderDelivery.minutes_before == minutes,
                            CalendarReminderDelivery.user_id == uid,
                        )
                    ).first()
                    if existing:
                        if existing.status in (
                            ReminderDeliveryStatus.SKIPPED,
                            ReminderDeliveryStatus.FAILED,
                        ):
                            existing.status = ReminderDeliveryStatus.PENDING
                            existing.due_at = due_at
                            existing.last_error = None
                            created += 1
                        continue
                    db.add(
                        CalendarReminderDelivery(
                            series_event_id=ev.id,
                            occurrence_starts_at=occ_key,
                            minutes_before=minutes,
                            user_id=uid,
                            due_at=due_at,
                            status=ReminderDeliveryStatus.PENDING,
                        )
                    )
                    created += 1
        return created
