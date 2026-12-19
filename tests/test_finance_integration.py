import os
import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.finance import FinanceTransaction
from app.models.session import UserSession
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository
from app.modules.finance.repository import FinanceRepository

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


def _post(client: TestClient, path: str, body: dict | None = None):
    return client.post(
        path,
        json=body or {},
        headers={"X-CSRF-Token": _csrf(client)},
    )


def _patch(client: TestClient, path: str, body: dict):
    return client.patch(
        path,
        json=body,
        headers={"X-CSRF-Token": _csrf(client)},
    )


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


def _sa_ready(client: TestClient, sa: User, db: Session) -> None:
    _login(client, sa.login_id, "SuperPass12345!")
    _complete_sa_mfa(db, sa)


def test_finance_income_expense_and_balance(
    integration_client: TestClient, super_admin: User, db_session: Session
):
    _sa_ready(integration_client, super_admin, db_session)
    cats = integration_client.get("/api/v1/finance/categories").json()
    in_cat = next(c for c in cats if c["code"] == "other_income")
    out_cat = next(c for c in cats if c["code"] == "other_expense")
    tx_date = date.today().isoformat()
    r1 = _post(
        integration_client,
        "/api/v1/finance/transactions",
        {
            "direction": "in",
            "category_id": in_cat["id"],
            "transaction_date": tx_date,
            "total_amount": "1000000.00",
            "description": "test income",
            "confirm_immediately": True,
        },
    )
    assert r1.status_code == 200
    r2 = _post(
        integration_client,
        "/api/v1/finance/transactions",
        {
            "direction": "out",
            "category_id": out_cat["id"],
            "transaction_date": tx_date,
            "total_amount": "250000.50",
            "description": "test expense",
            "confirm_immediately": True,
        },
    )
    assert r2.status_code == 200
    summary = integration_client.get("/api/v1/finance/summary").json()
    assert Decimal(summary["cumulative_balance"]) == Decimal("749999.50")


def test_ea_and_employee_finance_forbidden(
    integration_client: TestClient,
    employee_admin: User,
    employee_user: User,
):
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    assert integration_client.get("/api/v1/finance/summary").status_code == 403
    _login(integration_client, employee_user.login_id, "TestPass12345!")
    assert integration_client.get("/api/v1/finance/summary").status_code == 403


def test_sa_without_mfa_finance_forbidden(
    integration_client: TestClient, super_admin: User
):
    _login(integration_client, super_admin.login_id, "SuperPass12345!")
    assert integration_client.get("/api/v1/finance/summary").status_code == 403


def test_receipt_confirm_creates_finance_atomically(
    integration_client: TestClient,
    super_admin: User,
    employee_admin: User,
    employee_user: User,
    db_session: Session,
):
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    r = _post(
        integration_client,
        "/api/v1/assignments",
        {
            "title": "Finance link",
            "owner_user_id": str(employee_user.id),
            "amount_usd": "500000.00",
            "status": "in_progress",
        },
    )
    aid = r.json()["id"]
    _login(integration_client, employee_user.login_id, "TestPass12345!")
    cr = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims",
        {"input_currency": "usd", "input_amount": "200000.00"},
    )
    claim_id = cr.json()["id"]
    _sa_ready(integration_client, super_admin, db_session)
    conf = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims/{claim_id}/confirm",
        {},
    )
    assert conf.status_code == 200
    fin_repo = FinanceRepository()
    tx = fin_repo.get_transaction_by_claim(db_session, uuid.UUID(claim_id))
    assert tx is not None
    assert tx.total_amount == Decimal("200000.00")
    conf2 = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims/{claim_id}/confirm",
        {},
    )
    assert conf2.status_code == 200
    txs = db_session.query(FinanceTransaction).filter(
        FinanceTransaction.assignment_receipt_claim_id == uuid.UUID(claim_id)
    ).all()
    assert len(txs) == 1


def test_backfill_idempotent(
    integration_client: TestClient,
    super_admin: User,
    employee_admin: User,
    employee_user: User,
    db_session: Session,
):
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    r = _post(
        integration_client,
        "/api/v1/assignments",
        {
            "title": "Backfill",
            "owner_user_id": str(employee_user.id),
            "amount_usd": "100000.00",
            "status": "in_progress",
        },
    )
    aid = r.json()["id"]
    _login(integration_client, employee_user.login_id, "TestPass12345!")
    cr = _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims",
        {"input_currency": "usd", "input_amount": "50000.00"},
    )
    claim_id = uuid.UUID(cr.json()["id"])
    _sa_ready(integration_client, super_admin, db_session)
    _post(
        integration_client,
        f"/api/v1/assignments/{aid}/receipt-claims/{claim_id}/confirm",
        {},
    )
    fin_repo = FinanceRepository()
    tx = fin_repo.get_transaction_by_claim(db_session, claim_id)
    assert tx is not None
    db_session.delete(tx)
    db_session.commit()
    bf1 = _post(integration_client, "/api/v1/finance/backfill/receipt-claims", {})
    assert bf1.status_code == 200
    assert bf1.json()["created"] == 1
    bf2 = _post(integration_client, "/api/v1/finance/backfill/receipt-claims", {})
    assert bf2.status_code == 200
    assert bf2.json()["created"] == 0
    assert fin_repo.get_transaction_by_claim(db_session, claim_id) is not None


def test_transaction_revise_and_void(
    integration_client: TestClient, super_admin: User, db_session: Session
):
    _sa_ready(integration_client, super_admin, db_session)
    in_cat = next(
        c
        for c in integration_client.get("/api/v1/finance/categories").json()
        if c["code"] == "other_income"
    )
    created = _post(
        integration_client,
        "/api/v1/finance/transactions",
        {
            "direction": "in",
            "category_id": in_cat["id"],
            "transaction_date": date.today().isoformat(),
            "total_amount": "10000.00",
            "confirm_immediately": True,
        },
    ).json()
    tx_id = created["id"]
    revised = _patch(
        integration_client,
        f"/api/v1/finance/transactions/{tx_id}",
        {"total_amount": "12000.00", "reason": "fix"},
    )
    assert revised.status_code == 200
    assert revised.json()["total_amount"] == "12000.00"
    voided = _post(
        integration_client,
        f"/api/v1/finance/transactions/{tx_id}/void",
        {"void_reason": "mistake", "sync_receipt_claim": False},
    )
    assert voided.status_code == 200
    assert voided.json()["status"] == "voided"


def test_allowance_creates_outflow(
    integration_client: TestClient,
    super_admin: User,
    employee_user: User,
    db_session: Session,
):
    _sa_ready(integration_client, super_admin, db_session)
    r = _post(
        integration_client,
        "/api/v1/finance/allowances",
        {
            "employee_user_id": str(employee_user.id),
            "amount": "300000.00",
            "paid_at": date.today().isoformat(),
        },
    )
    assert r.status_code == 200
    summary = integration_client.get("/api/v1/finance/summary").json()
    assert Decimal(summary["cumulative_balance"]) == Decimal("-300000.00")


def test_excel_export(
    integration_client: TestClient, super_admin: User, db_session: Session
):
    _sa_ready(integration_client, super_admin, db_session)
    res = integration_client.get("/api/v1/finance/export")
    assert res.status_code == 200
    assert (
        res.headers.get("content-type", "")
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert res.headers.get("cache-control") == "no-store"
    assert len(res.content) > 100
