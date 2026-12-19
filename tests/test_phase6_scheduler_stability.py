import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.calendar import CalendarEvent, CalendarEventParticipant, RecurrenceFreq
from app.models.scheduler import CalendarReminderDelivery, ReminderDeliveryStatus
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository
from app.modules.calendar.reminder_planner import CalendarReminderPlanner
from app.modules.calendar.reminder_processor import CalendarReminderProcessor
from app.modules.calendar.repository import CalendarRepository

pytestmark = pytest.mark.skipif(
    os.getenv("TS3_INTEGRATION_TESTS", "0") != "1",
    reason="Set TS3_INTEGRATION_TESTS=1",
)


def test_horizon_rebuild_adds_future_occurrence(db_session: Session) -> None:
    repo = AuthRepository()
    emp = repo.create_user(
        db_session,
        login_id=f"test_{uuid.uuid4().hex[:8]}",
        display_name="E",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    settings = get_settings()
    cal_repo = CalendarRepository()
    start = datetime.now(timezone.utc) + timedelta(days=5)
    ev = CalendarEvent(
        title="weekly",
        starts_at=start,
        ends_at=start + timedelta(hours=1),
        recurrence_freq=RecurrenceFreq.WEEKLY,
        created_by_user_id=emp.id,
    )
    cal_repo.add_event(db_session, ev)
    cal_repo.add_participant(
        db_session,
        CalendarEventParticipant(event_id=ev.id, user_id=emp.id, role="participant"),
    )
    db_session.commit()
    planner = CalendarReminderPlanner(cal_repo, settings)
    planner.rebuild_for_event(db_session, ev.id, datetime.now(timezone.utc))
    db_session.commit()
    count = len(
        db_session.scalars(
            select(CalendarReminderDelivery).where(
                CalendarReminderDelivery.series_event_id == ev.id
            )
        ).all()
    )
    assert count >= 2


def test_cancelled_event_pending_skipped_on_process(db_session: Session) -> None:
    repo = AuthRepository()
    emp = repo.create_user(
        db_session,
        login_id=f"test_{uuid.uuid4().hex[:8]}",
        display_name="E",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    cal_repo = CalendarRepository()
    start = datetime.now(timezone.utc) + timedelta(hours=1)
    ev = CalendarEvent(
        title="cancel",
        starts_at=start,
        ends_at=start + timedelta(hours=1),
        cancelled_at=datetime.now(timezone.utc),
        created_by_user_id=emp.id,
    )
    cal_repo.add_event(db_session, ev)
    cal_repo.add_participant(
        db_session,
        CalendarEventParticipant(event_id=ev.id, user_id=emp.id, role="participant"),
    )
    db_session.add(
        CalendarReminderDelivery(
            series_event_id=ev.id,
            occurrence_starts_at=start,
            minutes_before=30,
            user_id=emp.id,
            due_at=datetime.now(timezone.utc) - timedelta(minutes=1),
            status=ReminderDeliveryStatus.PENDING,
        )
    )
    db_session.commit()
    proc = CalendarReminderProcessor()
    out = proc.process_due(db_session, datetime.now(timezone.utc))
    assert out["skipped"] >= 1
