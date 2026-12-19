import logging
import time
import uuid

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.modules.calendar.reminder_processor import CalendarReminderProcessor
from app.modules.screen_capture.retention import run_retention_purge_once
from app.modules.scheduler.lock import SchedulerLockService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("ts3.scheduler")

LOCK = CalendarReminderProcessor.LOCK_NAME
POLL_SECONDS = 60
RETENTION_EVERY_TICKS = 10


def run_once() -> None:
    settings = get_settings()
    worker_id = f"sched-{uuid.uuid4().hex[:8]}"
    locks = SchedulerLockService()
    processor = CalendarReminderProcessor()
    with SessionLocal() as db:
        holder = locks.try_acquire(db, LOCK, ttl_seconds=POLL_SECONDS + 30)
        if not holder:
            logger.info("lock busy, skip tick")
            return
        db.commit()
        try:
            from datetime import datetime, timezone

            result = processor.process_due(db, datetime.now(timezone.utc))
            logger.info("reminder tick %s", result)
        finally:
            with SessionLocal() as db2:
                locks.release(db2, LOCK, holder)
                db2.commit()


def main() -> None:
    logger.info("TS-3 scheduler worker started (calendar reminders, screen capture retention)")
    tick = 0
    while True:
        try:
            run_once()
            tick += 1
            if tick >= RETENTION_EVERY_TICKS:
                tick = 0
                run_retention_purge_once()
        except Exception:
            logger.exception("scheduler tick failed")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
