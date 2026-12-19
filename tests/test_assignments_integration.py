import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.assignment import AssignmentAuditEvent
from app.models.session import UserSession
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
    r = client.post(
        "/api/v1/auth/login",
        json={"login_id": login_id, "password": password},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert r.status_code == 200


def _post(client: TestClient, path: str, body: dict, headers: dict | None = None):
    h = {"X-CSRF-Token": _csrf(client)}
    if headers:
        h.update(headers)
    return client.post(path, json=body, headers=h)


def _patch(client: TestClient, path: str, body: dict):
    return client.patch(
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
        display_name="Worker",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    return u


@pytest.fixture
def other_employee(db_session: Session) -> User:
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


@pytest.fixture
def super_admin(db_session: Session) -> User:
    repo = AuthRepository()
    u = repo.create_user(
        db_session,
        login_id=f"super_{uuid.uuid4().hex[:8]}",
        display_name="SA",
        password_hash=hash_password("SuperPass12345!"),
        role=UserRole.SUPER_ADMIN,
    )
    db_session.commit()
    return u


def _complete_sa_mfa(db_session: Session, user: User) -> None:
    sess = (
        db_session.query(UserSession)
        .filter(UserSession.user_id == user.id)
        .order_by(UserSession.created_at.desc())
        .first()
    )
    assert sess is not None
    sess.mfa_complete = True
    db_session.commit()


def _create_assignment(
    client: TestClient, owner_id: str, amount: str = "1000000.00"
) -> dict:
    r = _post(
        client,
        "/api/v1/assignments",
        {
            "title": "Test assignment",
            "owner_user_id": owner_id,
            "amount_usd": amount,
            "status": "in_progress",
        },
    )
    assert r.status_code == 200
    return r.json()


def test_employee_creates_own_assignment(
    integration_client: TestClient,
    employee_user: User,
) -> None:
    _login(integration_client, employee_user.login_id, "TestPass12345!")
    r = _post(
        integration_client,
        "/api/v1/assignments",
        {
            "title": "Self registered",
            "amount_usd": "500.00",
            "status": "draft",
        },
    )
    assert r.status_code == 200
    assert r.json()["owner_user_id"] == str(employee_user.id)


def test_assignment_crud_and_rbac(
    integration_client: TestClient,
    employee_admin: User,
    employee_user: User,
    other_employee: User,
):
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    created = _create_assignment(integration_client, str(employee_user.id))
    aid = created["id"]

    _login(integration_client, employee_user.login_id, "TestPass12345!")
    r_own = integration_client.get(f"/api/v1/assignments/{aid}")
    assert r_own.status_code == 200

    _login(integration_client, other_employee.login_id, "TestPass12345!")
    r_forbidden = integration_client.get(f"/api/v1/assignments/{aid}")
    assert r_forbidden.status_code == 403

    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    r_list = integration_client.get("/api/v1/assignments")
    assert r_list.status_code == 200
    assert any(row["id"] == aid for row in r_list.json())


def test_status_transition_and_close(
    integration_client: TestClient, employee_admin: User, employee_user: User
):
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    r = _post(
        integration_client,
        "/api/v1/assignments",
        {
            "title": "Draft task",
            "owner_user_id": str(employee_user.id),
            "amount_usd": "500000.00",
            "status": "draft",
        },
    )
    aid = r.json()["id"]

    _login(integration_client, employee_user.login_id, "TestPass12345!")
    r_bad = _patch(integration_client, f"/api/v1/assignments/{aid}", {"status": "closed"})
    assert r_bad.status_code == 400

    r_ok = _patch(
        integration_client,
        f"/api/v1/assignments/{aid}",
        {"status": "in_progress", "status_note": "start"},
    )
    assert r_ok.status_code == 200

    r_close = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/close",
        {"close_reason": "done", "mark_completed": True},
    )
    assert r_close.status_code == 200
    assert r_close.json()["status"] == "closed"
    assert r_close.json()["completed_at"] is not None


def test_receipt_claims_totals_idempotency_and_confirm(
    integration_client: TestClient,
    employee_admin: User,
    employee_user: User,
    super_admin: User,
    db_session: Session,
):
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    created = _create_assignment(integration_client, str(employee_user.id), "1000000.00")
    aid = created["id"]

    _login(integration_client, employee_user.login_id, "TestPass12345!")
    idem = f"idem-{uuid.uuid4().hex}"
    r1 = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims",
        {"input_currency": "usd", "input_amount": "300000.00", "note": "first"},
        headers={"Idempotency-Key": idem},
    )
    assert r1.status_code == 200
    c1 = r1.json()["id"]

    r_dup = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims",
        {"input_currency": "usd", "input_amount": "300000.00"},
        headers={"Idempotency-Key": idem},
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["id"] == c1

    r2 = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims",
        {"input_currency": "usd", "input_amount": "200000.00"},
    )
    assert r2.status_code == 200
    c2 = r2.json()["id"]

    detail = integration_client.get(f"/api/v1/assignments/{aid}").json()
    assert detail["pending_received_usd"] == "500000.00"
    assert detail["confirmed_received_usd"] == "0"
    assert detail["remaining_usd"] == "1000000.00"

    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    r_confirm_forbidden = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims/{c1}/confirm",
        {},
    )
    assert r_confirm_forbidden.status_code == 403

    _login(integration_client, super_admin.login_id, "SuperPass12345!")
    _complete_sa_mfa(db_session, super_admin)
    r_confirm = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims/{c1}/confirm",
        {},
    )
    assert r_confirm.status_code == 200
    assert r_confirm.json()["status"] == "confirmed"

    r_confirm_again = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims/{c1}/confirm",
        {},
    )
    assert r_confirm_again.status_code == 200

    detail2 = integration_client.get(f"/api/v1/assignments/{aid}").json()
    assert detail2["confirmed_received_usd"] == "300000.00"
    assert detail2["remaining_usd"] == "700000.00"
    assert detail2["payment_complete"] is False

    audit_count = (
        db_session.query(AssignmentAuditEvent)
        .filter(AssignmentAuditEvent.assignment_id == uuid.UUID(aid))
        .count()
    )
    assert audit_count >= 3


def test_excess_claim_rejected(
    integration_client: TestClient, employee_admin: User, employee_user: User
):
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    created = _create_assignment(integration_client, str(employee_user.id), "100000.00")
    aid = created["id"]
    _login(integration_client, employee_user.login_id, "TestPass12345!")
    r = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims",
        {"input_currency": "usd", "input_amount": "150000.00"},
    )
    assert r.status_code == 400
