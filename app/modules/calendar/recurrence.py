import calendar
from datetime import datetime, timedelta, timezone
from typing import Iterator

from app.models.calendar import CalendarEvent, CalendarEventException, CalendarExceptionType, RecurrenceFreq


def _add_months(dt: datetime, months: int) -> datetime:
    month_index = dt.month - 1 + months
    year = dt.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    day = min(dt.day, last_day)
    return dt.replace(year=year, month=month, day=day)


def _aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def expand_occurrences(
    event: CalendarEvent,
    exceptions: list[CalendarEventException],
    range_start: datetime,
    range_end: datetime,
    max_count: int = 366,
) -> Iterator[dict]:
    """Yield occurrence dicts with occurrence_starts_at for series identity."""
    if event.cancelled_at:
        return
    rs = _aware(range_start)
    re = _aware(range_end)
    exc_map = { _aware(e.occurrence_starts_at): e for e in exceptions }

    def yield_one(start: datetime, end: datetime) -> Iterator[dict]:
        key = _aware(start)
        ex = exc_map.get(key)
        if ex and ex.exception_type == CalendarExceptionType.CANCELLED:
            return
        title = event.title
        desc = event.description
        loc = event.location
        s = start
        e = end
        all_day = event.all_day
        if ex and ex.exception_type == CalendarExceptionType.MODIFIED:
            title = ex.title or title
            desc = ex.description if ex.description is not None else desc
            loc = ex.location if ex.location is not None else loc
            if ex.starts_at:
                s = ex.starts_at
            if ex.ends_at:
                e = ex.ends_at
            if ex.all_day is not None:
                all_day = ex.all_day
        if _aware(e) < rs or _aware(s) > re:
            return
        yield {
            "event_id": str(event.id),
            "occurrence_starts_at": key.isoformat(),
            "title": title,
            "description": desc,
            "location": loc,
            "event_type": event.event_type,
            "color": event.color,
            "starts_at": _aware(s).isoformat(),
            "ends_at": _aware(e).isoformat(),
            "all_day": all_day,
            "assignment_id": str(event.assignment_id) if event.assignment_id else None,
            "owner_user_id": str(event.owner_user_id) if event.owner_user_id else None,
            "version": event.version,
        }

    start = _aware(event.starts_at)
    end = _aware(event.ends_at)
    duration = end - start

    if event.recurrence_freq == RecurrenceFreq.NONE or event.recurrence_freq is None:
        yield from yield_one(start, end)
        return

    interval = max(1, event.recurrence_interval or 1)
    until = event.recurrence_until
    count = 0
    current = start
    while count < max_count:
        if until and current.date() > until:
            break
        if current > re and until is None:
            break
        if current + duration >= rs:
            yield from yield_one(current, current + duration)
        count += 1
        if event.recurrence_freq == RecurrenceFreq.DAILY:
            current = current + timedelta(days=interval)
        elif event.recurrence_freq == RecurrenceFreq.WEEKLY:
            current = current + timedelta(weeks=interval)
        elif event.recurrence_freq == RecurrenceFreq.MONTHLY:
            current = _add_months(current, interval)
        else:
            break
        if until is None and current > re + timedelta(days=400):
            break
