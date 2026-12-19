import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.notification import Notification
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository
from app.modules.notifications.service import NotificationService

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


def test_calendar_crud_and_employee_read_only(
    integration_client: TestClient, employee_admin: User, employee: User
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    start = datetime.now(timezone.utc)
    end = start + timedelta(hours=1)
    created = _post(
        integration_client,
        "/api/v1/calendar/events",
        {
            "title": "회의",
            "starts_at": start.isoformat(),
            "ends_at": end.isoformat(),
            "recurrence_freq": "weekly",
            "recurrence_interval": 1,
        },
    ).json()
    assert created["title"] == "회의"
    eid = created["id"]
    listed = integration_client.get(
        "/api/v1/calendar/events",
        params={
            "from": (start - timedelta(days=1)).isoformat(),
            "to": (start + timedelta(days=30)).isoformat(),
        },
    )
    assert listed.status_code == 200
    assert len(listed.json()) >= 1
    _post(
        integration_client,
        f"/api/v1/calendar/events/{eid}/exceptions",
        {
            "occurrence_starts_at": start.isoformat(),
            "exception_type": "cancelled",
        },
    )
    assert _post(integration_client, f"/api/v1/calendar/events/{eid}/cancel", {}).status_code == 200
    integration_client.cookies.clear()
    _login(integration_client, employee.login_id, "TestPass12345!")
    assert (
        _post(
            integration_client,
            "/api/v1/calendar/events",
            {
                "title": "x",
                "starts_at": start.isoformat(),
                "ends_at": end.isoformat(),
            },
        ).status_code
        == 403
    )


def test_announcements_publish_and_draft_hidden(
    integration_client: TestClient, employee_admin: User, employee: User
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    draft = _post(
        integration_client,
        "/api/v1/announcements",
        {"title": "비공개", "body": "내용"},
    ).json()
    integration_client.cookies.clear()
    _login(integration_client, employee.login_id, "TestPass12345!")
    assert integration_client.get(f"/api/v1/announcements/{draft['id']}").status_code == 404
    integration_client.cookies.clear()
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    pub = _post(integration_client, f"/api/v1/announcements/{draft['id']}/publish", {}).json()
    integration_client.cookies.clear()
    _login(integration_client, employee.login_id, "TestPass12345!")
    detail = integration_client.get(f"/api/v1/announcements/{pub['id']}").json()
    assert detail["body"] == "내용"
    _post(integration_client, f"/api/v1/announcements/{pub['id']}/read", {})
    assert integration_client.get(f"/api/v1/announcements/{pub['id']}").json()["read"] is True


def test_notifications_dedupe_and_access(
    integration_client: TestClient, db_session: Session, employee: User, employee_admin: User
) -> None:
    svc = NotificationService()
    svc.emit(
        db_session,
        user_id=employee.id,
        notification_type="announcement_published",
        title="t",
        body="b",
        link_path="/announcements",
        dedupe_key="dedupe:test:1",
    )
    svc.emit(
        db_session,
        user_id=employee.id,
        notification_type="announcement_published",
        title="t2",
        body="b2",
        link_path="/announcements",
        dedupe_key="dedupe:test:1",
    )
    db_session.commit()
    _login(integration_client, employee.login_id, "TestPass12345!")
    rows = integration_client.get("/api/v1/notifications").json()
    assert len([r for r in rows if r["title"] == "t"]) == 1
    integration_client.cookies.clear()
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    if rows:
        nid = rows[0]["id"]
        assert integration_client.post(
            f"/api/v1/notifications/{nid}/read",
            headers={"X-CSRF-Token": _csrf(integration_client)},
        ).status_code == 404


def test_finance_notification_blocked_for_employee(
    db_session: Session, employee: User
) -> None:
    svc = NotificationService()
    row = svc.emit(
        db_session,
        user_id=employee.id,
        notification_type="finance_transaction_confirmed",
        title="secret",
        body="amt",
        link_path="/finance",
        dedupe_key="fin:1",
    )
    db_session.commit()
    assert row is None
    from sqlalchemy import func, select

    n = db_session.scalar(
        select(func.count()).select_from(Notification).where(Notification.dedupe_key == "fin:1")
    )
    assert int(n or 0) == 0
