from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.system.company_timezone import get_company_timezone, set_company_timezone
from app.modules.system.repository import SystemRepository


class SystemService:
    def __init__(self, settings: Settings, repository: SystemRepository) -> None:
        self._settings = settings
        self._repository = repository

    def health_status(self, db_session=None) -> dict[str, str]:
        db_ok = self._repository.is_database_healthy(db_session)
        if db_ok:
            return {"status": "ok", "database": "connected"}
        return {"status": "degraded", "database": "disconnected"}

    def server_time(self, db: Session | None = None) -> dict[str, str]:
        now_utc = datetime.now(timezone.utc)
        tz_name = (
            get_company_timezone(db, self._settings.company_timezone)
            if db is not None
            else self._settings.company_timezone
        )
        try:
            local_tz = ZoneInfo(tz_name)
        except Exception:
            tz_name = "UTC"
            local_tz = ZoneInfo("UTC")
        local_dt = now_utc.astimezone(local_tz)
        return {
            "utc": now_utc.isoformat().replace("+00:00", "Z"),
            "company_timezone": tz_name,
            "company_local": local_dt.isoformat(),
        }

    def update_company_timezone(self, db: Session, tz_name: str) -> dict[str, str]:
        set_company_timezone(db, tz_name)
        db.commit()
        return {"company_timezone": get_company_timezone(db, self._settings.company_timezone)}
