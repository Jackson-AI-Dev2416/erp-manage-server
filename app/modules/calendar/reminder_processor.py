import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.calendar import CalendarExceptionType
from app.models.scheduler import CalendarReminderDelivery, ReminderDeliveryStatus
from app.modules.calendar.repository import CalendarRepository
from app.modules.notifications.service import NotificationService


class CalendarReminderProcessor:
    LOCK_NAME = "calendar_reminders"

    def __init__(
        self,
        repository: CalendarRepository | None = None,
        notifications: NotificationService | None = None,
    ) -> None:
        self._repo = repository or CalendarRepository()
        self._notify = notifications or NotificationService()

    def _occurrence_active(
        self, db: Session, delivery: CalendarReminderDelivery
    ) -> tuple[bool, str, str]:
        ev = self._repo.get_event(db, delivery.series_event_id)
        if ev is None or ev.cancelled_at:
            return False, "", "event_cancelled"
        excs = self._repo.list_exceptions(db, ev.id)
        for ex in excs:
            if ex.occurrence_starts_at == delivery.occurrence_starts_at:
                if ex.exception_type == CalendarExceptionType.CANCELLED:
                    return False, ev.title, "occurrence_cancelled"
                title = ex.title or ev.title
                return True, title, "ok"
        return True, ev.title, "ok"

    def process_due(self, db: Session, now: datetime, limit: int = 100) -> dict:
        now = now.astimezone(timezone.utc)
        stmt = (
            select(CalendarReminderDelivery)
            .where(
                CalendarReminderDelivery.status == ReminderDeliveryStatus.PENDING,
                CalendarReminderDelivery.due_at <= now,
            )
            .order_by(CalendarReminderDelivery.due_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = list(db.scalars(stmt).all())
        sent = skipped = failed = 0
        for d in rows:
            d.attempts += 1
            ok, title, reason = self._occurrence_active(db, d)
            if not ok:
                d.status = ReminderDeliveryStatus.SKIPPED
                d.last_error = reason
                skipped += 1
                continue
            occ_iso = d.occurrence_starts_at.astimezone(timezone.utc).isoformat()
            dedupe = f"cal_remind:{d.series_event_id}:{occ_iso}:{d.minutes_before}:{d.user_id}"
            body = f"{title} — {d.minutes_before}분 후 시작"[:512]
            try:
                n = self._notify.emit(
                    db,
                    user_id=d.user_id,
                    notification_type="calendar_reminder",
                    title="일정 시작 예정",
                    body=body,
                    link_path="/calendar",
                    dedupe_key=dedupe,
                )
                d.status = ReminderDeliveryStatus.SENT
                if n:
                    d.notification_id = n.id
                sent += 1
            except Exception as exc:
                d.last_error = str(exc)[:512]
                if d.attempts >= 3:
                    d.status = ReminderDeliveryStatus.FAILED
                    failed += 1
        db.commit()
        return {"processed": len(rows), "sent": sent, "skipped": skipped, "failed": failed}
