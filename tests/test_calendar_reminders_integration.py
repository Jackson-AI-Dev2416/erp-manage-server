import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.notification import Notification
from app.models.scheduler import CalendarReminderDelivery, ReminderDeliveryStatus
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository
from app.modules.calendar.reminder_planner import CalendarReminderPlanner
from app.modules.calendar.reminder_processor import CalendarReminderProcessor
from app.modules.scheduler.lock import SchedulerLockService

pytestmark = pytest.mark.skipif(
    os.getenv("TS3_INTEGRATION_TESTS", "0") != "1",
    reason="Set TS3_INTEGRATION_TESTS=1 with isolated ts3_test",
)


def _csrf(client: TestClient) -> str:
    client.get("/api/v1/auth/csrf")
    return client.cookies.get("ts3_csrf") or ""


def _login(client: TestClient, login_id: str, password: str) -> None:
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"login_id": login_id, "password": password},
            headers={"X-CSRF-Token": _csrf(client)},
        ).status_code
        == 200
    )


def _post(client: TestClient, path: str, body: dict):
    return client.post(path, json=body, headers={"X-CSRF-Token": _csrf(client)})


@pytest.fixture
def employee(db_session: Session) -> User:
    repo = AuthRepository()
    u = repo.create_user(
        db_session,
        login_id=f"test_{uuid.uuid4().hex[:8]}",
        display_name="Emp",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    return u


@pytest.fixture
def employee_admin(db_session: Session) -> User:
    repo = AuthRepository()
    u = repo.create_user(
        db_session,
        login_id=f"test_ea_{uuid.uuid4().hex[:8]}",
        display_name="EA",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE_ADMIN,
    )
    db_session.commit()
    return u


def test_reminder_30_and_10_minutes(
    integration_client: TestClient, employee_admin: User, employee: User, db_session: Session
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    now = datetime.now(timezone.utc)
    start = now + timedelta(hours=2)
    end = start + timedelta(hours=1)
    created = _post(
        integration_client,
        "/api/v1/calendar/events",
        {
            "title": "리마인더 회의",
            "starts_at": start.isoformat(),
            "ends_at": end.isoformat(),
            "recurrence_freq": "none",
            "participant_ids": [str(employee.id)],
        },
    ).json()
    eid = uuid.UUID(created["id"])
    deliveries = db_session.scalars(
        select(CalendarReminderDelivery).where(
            CalendarReminderDelivery.series_event_id == eid,
            CalendarReminderDelivery.user_id == employee.id,
        )
    ).all()
    offsets = {d.minutes_before for d in deliveries}
    assert 30 in offsets and 10 in offsets
    due_30 = next(d for d in deliveries if d.minutes_before == 30)
    proc = CalendarReminderProcessor()
    fake_now = due_30.due_at + timedelta(seconds=1)
    result = proc.process_due(db_session, fake_now)
    assert result["sent"] >= 1
    notifs = db_session.scalars(
        select(Notification).where(
            Notification.user_id == employee.id,
            Notification.notification_type == "calendar_reminder",
        )
    ).all()
    assert any("30분 후" in (n.body or "") for n in notifs)


def test_cancelled_event_skips_reminder(
    integration_client: TestClient, employee_admin: User, employee: User, db_session: Session
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    start = datetime.now(timezone.utc) + timedelta(hours=1)
    created = _post(
        integration_client,
        "/api/v1/calendar/events",
        {
            "title": "취소될 일정",
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=1)).isoformat(),
            "participant_ids": [str(employee.id)],
        },
    ).json()
    eid = uuid.UUID(created["id"])
    assert _post(integration_client, f"/api/v1/calendar/events/{eid}/cancel", {}).status_code == 200
    pending = db_session.scalars(
        select(CalendarReminderDelivery).where(
            CalendarReminderDelivery.series_event_id == eid,
            CalendarReminderDelivery.status == ReminderDeliveryStatus.PENDING,
        )
    ).all()
    assert len(pending) == 0


def test_non_participant_no_delivery(
    integration_client: TestClient, employee_admin: User, employee: User, db_session: Session
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    start = datetime.now(timezone.utc) + timedelta(hours=3)
    created = _post(
        integration_client,
        "/api/v1/calendar/events",
        {
            "title": "참여자 없음",
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=1)).isoformat(),
            "participant_ids": [],
        },
    ).json()
    eid = uuid.UUID(created["id"])
    for uid in (employee.id, employee_admin.id):
        count = db_session.scalars(
            select(CalendarReminderDelivery).where(
                CalendarReminderDelivery.series_event_id == eid,
                CalendarReminderDelivery.user_id == uid,
            )
        ).all()
        assert len(count) == 0


def test_scheduler_lock_excludes_duplicate_holder(db_session: Session) -> None:
    locks = SchedulerLockService()
    lock_name = f"test_lock_{uuid.uuid4().hex[:8]}"
    h1 = locks.try_acquire(db_session, lock_name, ttl_seconds=120)
    assert h1 is not None
    db_session.commit()
    h2 = locks.try_acquire(db_session, lock_name, ttl_seconds=120)
    assert h2 is None


def test_recurring_exception_cancels_occurrence_reminder(
    integration_client: TestClient, employee_admin: User, employee: User, db_session: Session
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    start = datetime.now(timezone.utc) + timedelta(days=1)
    start = start.replace(hour=14, minute=0, second=0, microsecond=0)
    created = _post(
        integration_client,
        "/api/v1/calendar/events",
        {
            "title": "반복",
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=1)).isoformat(),
            "recurrence_freq": "weekly",
            "participant_ids": [str(employee.id)],
        },
    ).json()
    eid = uuid.UUID(created["id"])
    _post(
        integration_client,
        f"/api/v1/calendar/events/{eid}/exceptions",
        {
            "occurrence_starts_at": start.isoformat(),
            "exception_type": "cancelled",
        },
    )
    proc = CalendarReminderProcessor()
    due_rows = db_session.scalars(
        select(CalendarReminderDelivery).where(
            CalendarReminderDelivery.series_event_id == eid,
            CalendarReminderDelivery.occurrence_starts_at == start,
        )
    ).all()
    for row in due_rows:
        if row.status == ReminderDeliveryStatus.PENDING:
            proc.process_due(db_session, row.due_at + timedelta(seconds=1))
    skipped = db_session.scalars(
        select(CalendarReminderDelivery).where(
            CalendarReminderDelivery.series_event_id == eid,
            CalendarReminderDelivery.occurrence_starts_at == start,
            CalendarReminderDelivery.status == ReminderDeliveryStatus.SKIPPED,
        )
    ).all()
    assert len(skipped) >= 1 or all(
        r.status != ReminderDeliveryStatus.SENT
        for r in db_session.scalars(
            select(CalendarReminderDelivery).where(
                CalendarReminderDelivery.series_event_id == eid,
                CalendarReminderDelivery.occurrence_starts_at == start,
            )
        ).all()
    )


def test_planner_idempotent_rebuild(db_session: Session, employee_admin: User, employee: User) -> None:
    from app.models.calendar import CalendarEvent, CalendarEventParticipant, RecurrenceFreq
    from app.modules.calendar.repository import CalendarRepository

    repo = CalendarRepository()
    start = datetime.now(timezone.utc) + timedelta(hours=5)
    ev = CalendarEvent(
        title="플래너",
        starts_at=start,
        ends_at=start + timedelta(hours=1),
        recurrence_freq=RecurrenceFreq.NONE,
        created_by_user_id=employee_admin.id,
    )
    repo.add_event(db_session, ev)
    repo.add_participant(
        db_session,
        CalendarEventParticipant(event_id=ev.id, user_id=employee.id, role="participant"),
    )
    db_session.commit()
    planner = CalendarReminderPlanner()
    now = datetime.now(timezone.utc)
    n1 = planner.rebuild_for_event(db_session, ev.id, now)
    db_session.commit()
    n2 = planner.rebuild_for_event(db_session, ev.id, now)
    db_session.commit()
    total = db_session.scalars(
        select(CalendarReminderDelivery).where(CalendarReminderDelivery.series_event_id == ev.id)
    ).all()
    assert n1 >= 1
    assert len(total) == n1
