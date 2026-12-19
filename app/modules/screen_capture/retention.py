import logging

from app.core.database import SessionLocal
from app.modules.screen_capture.service import ScreenCaptureService
from app.modules.scheduler.lock import SchedulerLockService

logger = logging.getLogger("ts3.scheduler")

LOCK_NAME = "screen_capture_retention_purge"
LOCK_TTL_SECONDS = 660


def run_retention_purge_once() -> None:
    locks = SchedulerLockService()
    svc = ScreenCaptureService()
    with SessionLocal() as db:
        holder = locks.try_acquire(db, LOCK_NAME, ttl_seconds=LOCK_TTL_SECONDS)
        if not holder:
            logger.info("screen capture purge: lock busy")
            return
        db.commit()
        try:
            result = svc.purge_expired(db)
            db.commit()
            if result.get("purged"):
                logger.info("screen capture purge %s", result)
        except Exception:
            db.rollback()
            raise
        finally:
            with SessionLocal() as db2:
                locks.release(db2, LOCK_NAME, holder)
                db2.commit()
