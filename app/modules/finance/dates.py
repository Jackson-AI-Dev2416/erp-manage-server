from calendar import monthrange
from datetime import date, datetime
from zoneinfo import ZoneInfo


def company_today(tz_name: str) -> date:
    return datetime.now(ZoneInfo(tz_name)).date()


def company_date_from_utc_instant(instant: datetime, tz_name: str) -> date:
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=ZoneInfo("UTC"))
    return instant.astimezone(ZoneInfo(tz_name)).date()


def month_bounds(year: int, month: int) -> tuple[date, date]:
    last = monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)
