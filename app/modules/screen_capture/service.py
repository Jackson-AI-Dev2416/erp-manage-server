import json
import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.employee_profile import EmployeeProfile
from app.models.app_setting import AppSetting
from app.models.screen_capture import (
    DEFAULT_INTERVAL_SECONDS,
    DEFAULT_RETENTION_DAYS,
    MAX_INTERVAL_SECONDS,
    MAX_RETENTION_DAYS,
    MIN_INTERVAL_SECONDS,
    MIN_RETENTION_DAYS,
    SCREEN_CAPTURE_INTERVAL_KEY,
    SCREEN_CAPTURE_RETENTION_KEY,
    ScreenCapture,
)
from app.models.user import User, UserRole
from app.modules.screen_capture.repository import ScreenCaptureRepository
from app.modules.screen_capture import storage
from app.modules.system.company_timezone import get_company_timezone


class ScreenCaptureService:
    def __init__(
        self,
        repository: ScreenCaptureRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository or ScreenCaptureRepository()
        self._settings = settings or get_settings()

    def _require_super_admin(self, actor: User) -> None:
        if actor.role != UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    def _read_int_setting(
        self, db: Session, key: str, default: int, min_v: int, max_v: int
    ) -> int:
        row = db.get(AppSetting, key)
        if row is None:
            return default
        try:
            v = int(row.value.strip())
        except ValueError:
            return default
        return max(min_v, min(max_v, v))

    def _write_int_setting(self, db: Session, key: str, value: int) -> None:
        row = db.get(AppSetting, key)
        if row is None:
            db.add(AppSetting(key=key, value=str(value)))
        else:
            row.value = str(value)

    def get_policy(self, db: Session, *, user: User | None = None) -> dict:
        out = {
            "interval_seconds": self._read_int_setting(
                db,
                SCREEN_CAPTURE_INTERVAL_KEY,
                DEFAULT_INTERVAL_SECONDS,
                MIN_INTERVAL_SECONDS,
                MAX_INTERVAL_SECONDS,
            ),
            "retention_days": self._read_int_setting(
                db,
                SCREEN_CAPTURE_RETENTION_KEY,
                DEFAULT_RETENTION_DAYS,
                MIN_RETENTION_DAYS,
                MAX_RETENTION_DAYS,
            ),
        }
        if user is not None:
            db.refresh(user)
            out["capture_enabled"] = bool(user.screen_capture_enabled)
        return out

    def get_admin_settings(self, db: Session, actor: User) -> dict:
        self._require_super_admin(actor)
        return self.get_policy(db)

    def update_admin_settings(
        self,
        db: Session,
        actor: User,
        *,
        interval_seconds: int,
        retention_days: int,
    ) -> dict:
        self._require_super_admin(actor)
        if not (MIN_INTERVAL_SECONDS <= interval_seconds <= MAX_INTERVAL_SECONDS):
            raise HTTPException(status_code=400, detail="interval_seconds out of range")
        if not (MIN_RETENTION_DAYS <= retention_days <= MAX_RETENTION_DAYS):
            raise HTTPException(status_code=400, detail="retention_days out of range")
        self._write_int_setting(db, SCREEN_CAPTURE_INTERVAL_KEY, interval_seconds)
        self._write_int_setting(db, SCREEN_CAPTURE_RETENTION_KEY, retention_days)
        db.commit()
        return self.get_policy(db)

    async def upload_batch(
        self,
        db: Session,
        actor: User,
        *,
        captured_at: datetime,
        manifest_json: str,
        files: list[UploadFile],
    ) -> dict:
        db.refresh(actor)
        if not actor.screen_capture_enabled:
            raise HTTPException(status_code=403, detail="screen capture disabled for user")

        if captured_at.tzinfo is None:
            captured_at = captured_at.replace(tzinfo=timezone.utc)
        else:
            captured_at = captured_at.astimezone(timezone.utc)

        try:
            manifest = json.loads(manifest_json)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="invalid manifest") from exc
        if not isinstance(manifest, list) or len(manifest) != len(files):
            raise HTTPException(status_code=400, detail="manifest length mismatch")

        created: list[str] = []
        for item, upload in zip(manifest, files, strict=True):
            if not isinstance(item, dict):
                raise HTTPException(status_code=400, detail="invalid manifest item")
            monitor_index = int(item.get("monitor_index", 0))
            monitor_count = int(item.get("monitor_count", 0))
            if monitor_index < 1 or monitor_count < 1 or monitor_index > monitor_count:
                raise HTTPException(status_code=400, detail="invalid monitor indices")

            data = await upload.read()
            if len(data) > self._settings.screen_capture_max_file_bytes:
                raise HTTPException(status_code=400, detail="file too large")
            if not data.startswith(b"\xff\xd8"):
                raise HTTPException(status_code=400, detail="JPEG required")

            capture_id = uuid.uuid4()
            rel_file, rel_thumb = storage.relative_paths(actor.id, captured_at, capture_id)
            try:
                width, height = storage.save_jpeg_with_thumb(
                    self._settings, data, rel_file, rel_thumb
                )
            except Exception as exc:
                storage.delete_files(self._settings, rel_file, rel_thumb)
                raise HTTPException(status_code=400, detail="invalid image") from exc

            row = ScreenCapture(
                id=capture_id,
                user_id=actor.id,
                captured_at=captured_at,
                monitor_index=monitor_index,
                monitor_count=monitor_count,
                width=width,
                height=height,
                byte_size=len(data),
                file_path=rel_file,
                thumb_path=rel_thumb,
            )
            self._repo.insert(db, row)
            created.append(str(capture_id))

        db.commit()
        return {"created_ids": created, "count": len(created)}

    def list_users(self, db: Session, actor: User) -> list[dict]:
        self._require_super_admin(actor)
        rows = self._repo.list_user_summaries(db)
        return [
            {
                "user_id": str(u.id),
                "login_id": u.login_id,
                "display_name": u.display_name,
                "latest_captured_at": latest.isoformat() if latest else None,
                "capture_count": int(cnt or 0),
                "capture_enabled": bool(u.screen_capture_enabled),
            }
            for u, latest, cnt in rows
        ]

    def set_user_capture_enabled(
        self, db: Session, actor: User, user_id: uuid.UUID, *, enabled: bool
    ) -> dict:
        self._require_super_admin(actor)
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="user not found")
        profile = db.scalar(
            select(EmployeeProfile).where(EmployeeProfile.user_id == user_id).limit(1)
        )
        if profile is None:
            raise HTTPException(status_code=404, detail="employee profile not found")
        user.screen_capture_enabled = enabled
        db.commit()
        db.refresh(user)
        return {
            "user_id": str(user.id),
            "capture_enabled": bool(user.screen_capture_enabled),
        }

    def list_captures(
        self,
        db: Session,
        actor: User,
        *,
        user_id: uuid.UUID,
        before: datetime | None,
        from_date: date | None,
        to_date: date | None,
        limit: int,
    ) -> list[dict]:
        self._require_super_admin(actor)
        if from_date is not None and to_date is not None and from_date > to_date:
            raise HTTPException(status_code=400, detail="from must be on or before to")
        limit = max(1, min(limit, 120))
        tz_name = get_company_timezone(db, self._settings.company_timezone)
        captured_from, captured_to_exclusive = _company_day_bounds(from_date, to_date, tz_name)
        rows = self._repo.list_for_user(
            db,
            user_id,
            before=before,
            captured_from=captured_from,
            captured_to_exclusive=captured_to_exclusive,
            limit=limit,
        )
        return [self._row_to_json(r) for r in rows]

    def _row_to_json(self, row: ScreenCapture) -> dict:
        return {
            "id": str(row.id),
            "user_id": str(row.user_id),
            "captured_at": row.captured_at.isoformat(),
            "monitor_index": row.monitor_index,
            "monitor_count": row.monitor_count,
            "width": row.width,
            "height": row.height,
            "byte_size": row.byte_size,
        }

    def resolve_file_path(
        self,
        db: Session,
        actor: User,
        capture_id: uuid.UUID,
        *,
        variant: str,
    ) -> tuple[str, str]:
        self._require_super_admin(actor)
        row = self._repo.get_by_id(db, capture_id)
        if row is None:
            raise HTTPException(status_code=404, detail="not found")
        rel = row.thumb_path if variant == "thumb" else row.file_path
        path = storage.safe_resolve(self._settings, rel)
        if path is None:
            raise HTTPException(status_code=404, detail="file missing")
        media = "image/jpeg"
        filename = f"{capture_id}-{variant}.jpg"
        return str(path), filename

    def delete_ids(self, db: Session, actor: User, ids: list[uuid.UUID]) -> dict:
        self._require_super_admin(actor)
        rows = self._repo.delete_by_ids(db, ids)
        for row in rows:
            storage.delete_files(self._settings, row.file_path, row.thumb_path)
        db.commit()
        return {"deleted": len(rows)}

    def delete_all_for_user(self, db: Session, actor: User, user_id: uuid.UUID) -> dict:
        self._require_super_admin(actor)
        rows = self._repo.delete_all_for_user(db, user_id)
        for row in rows:
            storage.delete_files(self._settings, row.file_path, row.thumb_path)
        db.commit()
        return {"deleted": len(rows)}

    def purge_expired(self, db: Session) -> dict:
        policy = self.get_policy(db)
        days = policy["retention_days"]
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        total = 0
        while True:
            batch = self._repo.list_expired(db, cutoff, limit=200)
            if not batch:
                break
            for row in batch:
                storage.delete_files(self._settings, row.file_path, row.thumb_path)
            ids = [r.id for r in batch]
            self._repo.delete_by_ids(db, ids)
            total += len(batch)
            db.commit()
        return {"purged": total, "cutoff": cutoff.isoformat()}


def _company_day_bounds(
    from_date: date | None,
    to_date: date | None,
    tz_name: str,
) -> tuple[datetime | None, datetime | None]:
    """Inclusive company-local calendar dates → UTC-aware [start, end)."""
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("UTC")
    start = datetime.combine(from_date, time.min, tzinfo=tz) if from_date else None
    end = (
        datetime.combine(to_date + timedelta(days=1), time.min, tzinfo=tz) if to_date else None
    )
    return start, end
