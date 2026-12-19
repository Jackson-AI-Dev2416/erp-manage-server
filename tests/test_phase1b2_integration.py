import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.audit_event import AuditEvent
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository

pytestmark = pytest.mark.skipif(
    os.getenv("TS3_INTEGRATION_TESTS", "0") != "1",
    reason="Set TS3_INTEGRATION_TESTS=1 with migrated PostgreSQL",
)


def _csrf(client: TestClient) -> str:
    client.get("/api/v1/auth/csrf")
    return client.cookies.get("ts3_csrf") or ""


def _login(client: TestClient, login_id: str, password: str):
    csrf = _csrf(client)
    return client.post(
        "/api/v1/auth/login",
        json={"login_id": login_id, "password": password},
        headers={"X-CSRF-Token": csrf},
    )


def _post(client: TestClient, path: str, body: dict):
    csrf = _csrf(client)
    return client.post(
        path,
        json=body,
        headers={"X-CSRF-Token": csrf},
    )


@pytest.fixture
def super_admin(db_session: Session) -> User:
    repo = AuthRepository()
    lid = f"super_{uuid.uuid4().hex[:8]}"
    user = repo.create_user(
        db_session,
        login_id=lid,
        display_name="SA",
        password_hash=hash_password("SuperPass12345!"),
        role=UserRole.SUPER_ADMIN,
    )
    db_session.commit()
    return user


def _login_sa(client: TestClient, user: User) -> None:
    r = _login(client, user.login_id, "SuperPass12345!")
    assert r.status_code == 200
    me = client.get("/api/v1/auth/me").json()
    assert me["mfa_complete"] is True


def test_sa_can_use_admin_api_after_login(
    integration_client: TestClient, super_admin: User
) -> None:
    _login_sa(integration_client, super_admin)
    users = integration_client.get("/api/v1/users")
    assert users.status_code == 200


def test_employee_cannot_create_users(
    integration_client: TestClient, db_session: Session
) -> None:
    repo = AuthRepository()
    emp = repo.create_user(
        db_session,
        login_id=f"test_{uuid.uuid4().hex[:8]}",
        display_name="E",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    _login(integration_client, emp.login_id, "TestPass12345!")
    r = _post(
        integration_client,
        "/api/v1/users",
        {
            "login_id": "newuser",
            "display_name": "N",
            "password": "TestPass12345!",
            "role": "EMPLOYEE",
        },
    )
    assert r.status_code == 403


def test_rbac_probes(
    integration_client: TestClient, db_session: Session, super_admin: User
) -> None:
    _login_sa(integration_client, super_admin)
    assert integration_client.get("/api/v1/rbac-test/admin-probe").status_code == 200

    repo = AuthRepository()
    ea = repo.create_user(
        db_session,
        login_id=f"test_{uuid.uuid4().hex[:8]}",
        display_name="EA",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE_ADMIN,
    )
    db_session.commit()
    integration_client.cookies.clear()
    _login(integration_client, ea.login_id, "TestPass12345!")
    assert integration_client.get("/api/v1/rbac-test/finance-probe").status_code == 403
    assert integration_client.get("/api/v1/rbac-test/employee-admin-probe").status_code == 200
    assert (
        integration_client.post("/api/v1/rbac-test/users-mutation-probe").status_code == 200
    )


def test_last_super_admin_protected(
    integration_client: TestClient, super_admin: User, db_session: Session
) -> None:
    _login_sa(integration_client, super_admin)
    r = client_patch(integration_client, super_admin.id, {"is_active": False})
    assert r.status_code == 400
    r2 = client_patch(integration_client, super_admin.id, {"role": "EMPLOYEE"})
    assert r2.status_code == 400


def client_patch(client: TestClient, user_id, body: dict):
    csrf = _csrf(client)
    return client.patch(
        f"/api/v1/users/{user_id}",
        json=body,
        headers={"X-CSRF-Token": csrf},
    )


def test_role_change_invalidates_sessions(
    integration_client: TestClient, super_admin: User, db_session: Session
) -> None:
    _login_sa(integration_client, super_admin)
    repo = AuthRepository()
    emp = repo.create_user(
        db_session,
        login_id=f"test_{uuid.uuid4().hex[:8]}",
        display_name="E",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    emp_client = TestClient(integration_client.app)
    _login(emp_client, emp.login_id, "TestPass12345!")
    old_session = emp_client.cookies.get("ts3_session")
    assert emp_client.get("/api/v1/auth/me").status_code == 200

    integration_client.cookies.clear()
    _login_sa(integration_client, super_admin)
    client_patch(integration_client, emp.id, {"role": "EMPLOYEE_ADMIN"})

    emp_client.cookies.set("ts3_session", old_session)
    assert emp_client.get("/api/v1/auth/me").status_code == 401


def test_audit_no_secrets(
    integration_client: TestClient, super_admin: User, db_session: Session
) -> None:
    _login_sa(integration_client, super_admin)
    rows = db_session.scalars(select(AuditEvent)).all()
    assert rows
    blob = " ".join((r.detail or "") for r in rows).lower()
    assert "superpass" not in blob
    assert "secret" not in blob


def test_deactivate_blocks_session(
    integration_client: TestClient, super_admin: User, db_session: Session
) -> None:
    _login_sa(integration_client, super_admin)
    repo = AuthRepository()
    emp = repo.create_user(
        db_session,
        login_id=f"test_{uuid.uuid4().hex[:8]}",
        display_name="E",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    c2 = TestClient(integration_client.app)
    _login(c2, emp.login_id, "TestPass12345!")
    client_patch(integration_client, emp.id, {"is_active": False})
    assert c2.get("/api/v1/auth/me").status_code == 401
