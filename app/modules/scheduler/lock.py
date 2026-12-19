import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.scheduler import SchedulerLock


class SchedulerLockService:
    def try_acquire(
        self, db: Session, lock_name: str, ttl_seconds: int = 90
    ) -> str | None:
        holder = f"worker-{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=ttl_seconds)
        row = db.get(SchedulerLock, lock_name)
        if row is not None:
            if row.expires_at > now and row.holder_id != holder:
                return None
            row.holder_id = holder
            row.expires_at = expires
            db.flush()
            return holder
        db.add(SchedulerLock(lock_name=lock_name, holder_id=holder, expires_at=expires))
        try:
            db.flush()
            return holder
        except IntegrityError:
            db.rollback()
            stmt = (
                update(SchedulerLock)
                .where(
                    SchedulerLock.lock_name == lock_name,
                    SchedulerLock.expires_at <= now,
                )
                .values(holder_id=holder, expires_at=expires)
                .returning(SchedulerLock.lock_name)
            )
            if db.execute(stmt).first() is not None:
                return holder
            return None

    def release(self, db: Session, lock_name: str, holder_id: str) -> None:
        row = db.get(SchedulerLock, lock_name)
        if row and row.holder_id == holder_id:
            row.expires_at = datetime.now(timezone.utc)
            db.flush()
