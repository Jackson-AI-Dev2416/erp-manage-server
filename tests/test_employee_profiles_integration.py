import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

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
    r = client.post(
        "/api/v1/auth/login",
        json={"login_id": login_id, "password": password},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200


def _post(client: TestClient, path: str, body: dict):
    return client.post(
        path,
        json=body,
        headers={"X-CSRF-Token": _csrf(client)},
    )


def _patch(client: TestClient, path: str, body: dict):
    return client.patch(
        path,
        json=body,
        headers={"X-CSRF-Token": _csrf(client)},
    )


def _delete(client: TestClient, path: str):
    return client.delete(path, headers={"X-CSRF-Token": _csrf(client)})


def _profile_payload(user_id: uuid.UUID, **extra: object) -> dict:
    data: dict = {
        "user_id": str(user_id),
        "gender": "MALE",
        "birth_date": "2007-01-01",
        "hire_date": "2026-11-01",
    }
    data.update(extra)
    return data


@pytest.fixture
def employee_admin(db_session: Session) -> User:
    repo = AuthRepository()
    u = repo.create_user(
        db_session,
        login_id=f"test_ea_{uuid.uuid4().hex[:8]}",
        display_name="EA User",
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
        display_name="Employee",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    return u


@pytest.fixture
def second_employee(db_session: Session) -> User:
    repo = AuthRepository()
    u = repo.create_user(
        db_session,
        login_id=f"test_{uuid.uuid4().hex[:8]}",
        display_name="Other",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    return u


def test_create_and_get_profile(
    integration_client: TestClient, employee_admin: User, employee_user: User
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    r = _post(
        integration_client,
        "/api/v1/employees/profiles",
        _profile_payload(
            employee_user.id,
            major="Backend",
            skills="Python",
            hire_date="2024-01-15",
            notes="note",
        ),
    )
    assert r.status_code == 201
    data = r.json()
    assert data["user_id"] == str(employee_user.id)
    assert data["display_name"] == "Employee"
    assert data["major"] == "Backend"

    g = integration_client.get(f"/api/v1/employees/profiles/{employee_user.id}")
    assert g.status_code == 200
    assert g.json()["skills"] == "Python"


def test_duplicate_profile_blocked(
    integration_client: TestClient, employee_admin: User, employee_user: User
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    _post(
        integration_client,
        "/api/v1/employees/profiles",
        _profile_payload(employee_user.id, major="A"),
    )
    r = _post(
        integration_client,
        "/api/v1/employees/profiles",
        _profile_payload(employee_user.id, major="B"),
    )
    assert r.status_code == 409


def test_update_profile(
    integration_client: TestClient, employee_admin: User, employee_user: User
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    _post(
        integration_client,
        "/api/v1/employees/profiles",
        _profile_payload(employee_user.id, major="Old"),
    )
    r = _patch(
        integration_client,
        f"/api/v1/employees/profiles/{employee_user.id}",
        {"major": "New"},
    )
    assert r.status_code == 200
    assert r.json()["major"] == "New"
    assert r.json()["updated_at"] >= r.json()["created_at"]


def test_missing_user_on_create(
    integration_client: TestClient, employee_admin: User
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    r = _post(
        integration_client,
        "/api/v1/employees/profiles",
        _profile_payload(uuid.uuid4(), major="X"),
    )
    assert r.status_code == 404


def test_profile_not_found(
    integration_client: TestClient, employee_admin: User, employee_user: User
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    r = integration_client.get(f"/api/v1/employees/profiles/{employee_user.id}")
    assert r.status_code == 404


def test_employee_admin_can_manage(
    integration_client: TestClient, employee_admin: User, employee_user: User
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    assert (
        _post(
            integration_client,
            "/api/v1/employees/profiles",
            _profile_payload(employee_user.id),
        ).status_code
        == 201
    )
    assert integration_client.get("/api/v1/employees/profiles").status_code == 200


def test_employee_cannot_list(
    integration_client: TestClient, employee_user: User, employee_admin: User
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    _post(
        integration_client,
        "/api/v1/employees/profiles",
        _profile_payload(employee_user.id, major="M"),
    )
    integration_client.cookies.clear()
    _login(integration_client, employee_user.login_id, "TestPass12345!")
    assert integration_client.get("/api/v1/employees/profiles").status_code == 403


def test_employee_can_read_own(
    integration_client: TestClient, employee_admin: User, employee_user: User
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    _post(
        integration_client,
        "/api/v1/employees/profiles",
        _profile_payload(employee_user.id, major="Mine"),
    )
    integration_client.cookies.clear()
    _login(integration_client, employee_user.login_id, "TestPass12345!")
    me = integration_client.get("/api/v1/employees/profiles/me")
    assert me.status_code == 200
    assert me.json()["major"] == "Mine"


def test_employee_cannot_read_other(
    integration_client: TestClient,
    employee_admin: User,
    employee_user: User,
    second_employee: User,
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    _post(
        integration_client,
        "/api/v1/employees/profiles",
        _profile_payload(second_employee.id, major="Secret"),
    )
    integration_client.cookies.clear()
    _login(integration_client, employee_user.login_id, "TestPass12345!")
    r = integration_client.get(f"/api/v1/employees/profiles/{second_employee.id}")
    assert r.status_code == 403


def test_employee_cannot_update_other(
    integration_client: TestClient,
    employee_admin: User,
    employee_user: User,
    second_employee: User,
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    _post(
        integration_client,
        "/api/v1/employees/profiles",
        _profile_payload(second_employee.id),
    )
    integration_client.cookies.clear()
    _login(integration_client, employee_user.login_id, "TestPass12345!")
    r = _patch(
        integration_client,
        f"/api/v1/employees/profiles/{second_employee.id}",
        {"major": "Hack"},
    )
    assert r.status_code == 403


def test_inactive_user_profile_preserved(
    integration_client: TestClient,
    employee_admin: User,
    employee_user: User,
    db_session: Session,
) -> None:
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    _post(
        integration_client,
        "/api/v1/employees/profiles",
        _profile_payload(employee_user.id, major="Keep"),
    )
    employee_user.is_active = False
    db_session.commit()
    r = integration_client.get(f"/api/v1/employees/profiles/{employee_user.id}")
    assert r.status_code == 200
    assert r.json()["is_active"] is False
    assert r.json()["major"] == "Keep"


def test_deleted_employee_login_id_can_reregister(
    integration_client: TestClient,
    employee_admin: User,
    db_session: Session,
) -> None:
    repo = AuthRepository()
    login_id = f"reuse_{uuid.uuid4().hex[:8]}"
    user = repo.create_user(
        db_session,
        login_id=login_id,
        display_name="To Delete",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()

    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    assert (
        _post(
            integration_client,
            "/api/v1/employees/profiles",
            _profile_payload(user.id, display_name="To Delete"),
        ).status_code
        == 201
    )
    assert _delete(integration_client, f"/api/v1/employees/profiles/{user.id}").status_code == 204

    created = integration_client.post(
        "/api/v1/users",
        json={
            "login_id": login_id,
            "display_name": "New Hire",
            "role": "EMPLOYEE",
        },
        headers={"X-CSRF-Token": _csrf(integration_client)},
    )
    assert created.status_code == 201
    assert created.json()["id"] == str(user.id)
    assert created.json()["login_id"] == login_id

    profile = _post(
        integration_client,
        "/api/v1/employees/profiles",
        _profile_payload(user.id, display_name="New Hire"),
    )
    assert profile.status_code == 201
