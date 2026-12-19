import logging
import time
from datetime import datetime, timezone

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.backup_run import BackupRunKind
from app.modules.ops.backup_service import BackupService
from app.modules.scheduler.lock import SchedulerLockService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("ts3.backup_worker")

LOCK_NAME = "daily_backup"
POLL_SECONDS = 300


def main() -> None:
    logger.info("TS-3 backup worker started")
    settings = get_settings()
    if not settings.backup_encryption_key or not settings.backup_encryption_key.strip():
        logger.error("BACKUP_ENCRYPTION_KEY missing; backup worker exiting")
        raise SystemExit(1)
    locks = SchedulerLockService()
    backup = BackupService(settings)
    while True:
        holder: str | None = None
        try:
            with SessionLocal() as db:
                holder = locks.try_acquire(db, LOCK_NAME, ttl_seconds=POLL_SECONDS + 60)
                db.commit()
            if holder:
                with SessionLocal() as db:
                    if backup.should_run_scheduled_backup(db, datetime.now(timezone.utc)):
                        logger.info("starting scheduled backup")
                        run = backup.create_backup(db, BackupRunKind.SCHEDULED)
                        logger.info("backup status=%s", run.status.value)
        except Exception:
            logger.exception("backup worker tick failed")
        finally:
            if holder:
                with SessionLocal() as db2:
                    locks.release(db2, LOCK_NAME, holder)
                    db2.commit()
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
