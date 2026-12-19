import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository

pytestmark = pytest.mark.skipif(
    os.getenv("TS3_INTEGRATION_TESTS", "0") != "1",
    reason="Set TS3_INTEGRATION_TESTS=1 with isolated ts3_test",
)


def _csrf(client: TestClient) -> str:
    client.get("/api/v1/auth/csrf")
    return client.cookies.get("ts3_csrf") or ""


def _login(client: TestClient, login_id: str, password: str) -> None:
    csrf = _csrf(client)
    client.post(
        "/api/v1/auth/login",
        json={"login_id": login_id, "password": password},
        headers={"X-CSRF-Token": csrf},
    )


def _post(client: TestClient, path: str, body: dict):
    return client.post(
        path,
        json=body,
        headers={"X-CSRF-Token": _csrf(client)},
    )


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


@pytest.fixture
def employee_user(db_session: Session) -> User:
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


def test_sensitive_encrypted_at_rest(
    integration_client: TestClient,
    employee_admin: User,
    employee_user: User,
    db_session: Session,
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    r = _post(
        integration_client,
        "/api/v1/employees/profiles",
        {
            "user_id": str(employee_user.id),
            "birth_date": "1990-05-20",
            "contact": "01012345678",
        },
    )
    assert r.status_code == 201
    assert r.json()["birth_date"] == "1990-05-20"
    sens = db_session.execute(
        text(
            "SELECT birth_date_encrypted, contact_encrypted FROM employee_profile_sensitive LIMIT 1"
        )
    ).first()
    assert sens is not None
    assert sens.birth_date_encrypted is not None
    assert b"1990" not in sens.birth_date_encrypted
    assert b"010" not in sens.contact_encrypted


def test_search_and_export(
    integration_client: TestClient, employee_admin: User, employee_user: User
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    _post(
        integration_client,
        "/api/v1/employees/profiles",
        {"user_id": str(employee_user.id), "major": "SearchableMajor"},
    )
    lst = integration_client.get(
        "/api/v1/employees/profiles",
        params={"q": "Searchable"},
    )
    assert lst.status_code == 200
    assert len(lst.json()) >= 1
    exp = integration_client.get("/api/v1/employees/profiles/export")
    assert exp.status_code == 200
    assert exp.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


def test_encryption_key_missing_blocks_sensitive(
    integration_client: TestClient,
    employee_admin: User,
    employee_user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EMPLOYEE_FIELD_ENCRYPTION_KEY", "")
    get_settings.cache_clear()
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    r = _post(
        integration_client,
        "/api/v1/employees/profiles",
        {
            "user_id": str(employee_user.id),
            "contact": "01099998888",
        },
    )
    assert r.status_code == 503
    get_settings.cache_clear()
