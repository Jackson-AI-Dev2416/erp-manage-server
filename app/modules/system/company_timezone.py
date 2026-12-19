from zoneinfo import ZoneInfo, available_timezones

from sqlalchemy.orm import Session

from app.models.app_setting import AppSetting

COMPANY_TZ_KEY = "company_timezone"


def get_company_timezone(db: Session, fallback: str) -> str:
    row = db.get(AppSetting, COMPANY_TZ_KEY)
    if row is None:
        return _safe_tz(fallback)
    return _safe_tz(row.value, fallback)


def set_company_timezone(db: Session, tz_name: str) -> str:
    tz = _safe_tz(tz_name)
    row = db.get(AppSetting, COMPANY_TZ_KEY)
    if row is None:
        db.add(AppSetting(key=COMPANY_TZ_KEY, value=tz))
    else:
        row.value = tz
    db.flush()
    return tz


def _safe_tz(name: str, fallback: str = "UTC") -> str:
    try:
        ZoneInfo(name)
        return name
    except Exception:
        if fallback != name:
            try:
                ZoneInfo(fallback)
                return fallback
            except Exception:
                pass
        return "UTC"


def list_common_timezones() -> list[str]:
    preferred = [
        "Asia/Seoul",
        "Asia/Vladivostok",
        "Asia/Tokyo",
        "Asia/Shanghai",
        "Europe/Moscow",
        "UTC",
    ]
    all_tz = sorted(available_timezones())
    out = [t for t in preferred if t in all_tz]
    for t in all_tz:
        if t not in out:
            out.append(t)
    return out
