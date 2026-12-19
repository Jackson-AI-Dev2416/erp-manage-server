import os
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import hash_password
from app.main import app
from app.models.finance import FinanceTransaction
from app.models.session import UserSession
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository
from app.modules.finance.repository import FinanceRepository

pytestmark = pytest.mark.skipif(
    os.getenv("TS3_INTEGRATION_TESTS", "0") != "1",
    reason="Set TS3_INTEGRATION_TESTS=1 with isolated ts3_test",
)


def _make_thread_client(pg_engine) -> TestClient:
    SessionLocal = sessionmaker(bind=pg_engine)

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def _csrf(client: TestClient) -> str:
    client.get("/api/v1/auth/csrf")
    return client.cookies.get("ts3_csrf") or ""


def _copy_cookies(source: TestClient, target: TestClient) -> None:
    for name, value in source.cookies.items():
        target.cookies.set(name, value)


def _login(client: TestClient, login_id: str, password: str) -> None:
    r = client.post(
        "/api/v1/auth/login",
        json={"login_id": login_id, "password": password},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert r.status_code == 200


def _complete_sa_mfa(db: Session, user: User) -> None:
    sess = (
        db.query(UserSession)
        .filter(UserSession.user_id == user.id)
        .order_by(UserSession.created_at.desc())
        .first()
    )
    assert sess is not None
    sess.mfa_complete = True
    db.commit()


def _complete_sa_mfa_fresh(engine, user_id: uuid.UUID) -> None:
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as db:
        sess = (
            db.query(UserSession)
            .filter(UserSession.user_id == user_id)
            .order_by(UserSession.created_at.desc())
            .first()
        )
        assert sess is not None
        sess.mfa_complete = True
        db.commit()


@pytest.fixture
def parallel_client_factory(pg_engine, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()
    SessionLocal = sessionmaker(bind=pg_engine)

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    def factory() -> TestClient:
        return TestClient(app)

    yield factory
    app.dependency_overrides.clear()
    get_settings.cache_clear()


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


def test_parallel_receipt_confirm_single_finance_tx(
    parallel_client_factory,
    pg_engine,
    super_admin: User,
    employee_admin: User,
    employee_user: User,
    db_session: Session,
):
    sa_login = super_admin.login_id
    setup = parallel_client_factory()
    _login(setup, employee_admin.login_id, "TestPass12345!")
    aid = setup.post(
        "/api/v1/assignments",
        json={
            "title": "Concurrent",
            "owner_user_id": str(employee_user.id),
            "amount_usd": "100000.00",
            "status": "in_progress",
        },
        headers={"X-CSRF-Token": _csrf(setup)},
    ).json()["id"]
    _login(setup, employee_user.login_id, "TestPass12345!")
    claim_id = setup.post(
        f"/api/v1/assignments/{aid}/receipt-claims",
        json={"input_currency": "usd", "input_amount": "40000.00"},
        headers={"X-CSRF-Token": _csrf(setup)},
    ).json()["id"]
    _login(setup, sa_login, "SuperPass12345!")
    _complete_sa_mfa(db_session, super_admin)
    sa_csrf = _csrf(setup)

    def confirm_once() -> int:
        client = parallel_client_factory()
        _copy_cookies(setup, client)
        r = client.post(
            f"/api/v1/assignments/{aid}/receipt-claims/{claim_id}/confirm",
            json={},
            headers={"X-CSRF-Token": sa_csrf},
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(lambda _: confirm_once(), range(8)))

    assert all(c in (200, 400, 409) for c in codes)
    assert codes.count(200) >= 1
    fin = FinanceRepository()
    txs = (
        db_session.query(FinanceTransaction)
        .filter(FinanceTransaction.assignment_receipt_claim_id == uuid.UUID(claim_id))
        .all()
    )
    assert len(txs) == 1
    assert txs[0].total_amount == Decimal("40000.00")


def test_parallel_idempotent_receipt_claim_post(
    parallel_client_factory,
    employee_admin: User,
    employee_user: User,
):
    emp_login = employee_user.login_id
    setup = parallel_client_factory()
    _login(setup, employee_admin.login_id, "TestPass12345!")
    aid = setup.post(
        "/api/v1/assignments",
        json={
            "title": "Idem",
            "owner_user_id": str(employee_user.id),
            "amount_usd": "50000.00",
            "status": "in_progress",
        },
        headers={"X-CSRF-Token": _csrf(setup)},
    ).json()["id"]
    _login(setup, emp_login, "TestPass12345!")
    idem = f"parallel-{uuid.uuid4().hex}"
    emp_csrf = _csrf(setup)

    def post_claim() -> str:
        client = parallel_client_factory()
        _copy_cookies(setup, client)
        r = client.post(
            f"/api/v1/assignments/{aid}/receipt-claims",
            json={"input_currency": "usd", "input_amount": "10000.00"},
            headers={
                "X-CSRF-Token": emp_csrf,
                "Idempotency-Key": idem,
            },
        )
        assert r.status_code == 200
        return r.json()["id"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(lambda _: post_claim(), range(6)))

    assert len(set(ids)) == 1


def test_parallel_backfill_idempotent(
    parallel_client_factory,
    pg_engine,
    super_admin: User,
    employee_admin: User,
    employee_user: User,
    db_session: Session,
):
    sa_login = super_admin.login_id
    setup = parallel_client_factory()
    _login(setup, employee_admin.login_id, "TestPass12345!")
    aid = setup.post(
        "/api/v1/assignments",
        json={
            "title": "Backfill parallel",
            "owner_user_id": str(employee_user.id),
            "amount_usd": "80000.00",
            "status": "in_progress",
        },
        headers={"X-CSRF-Token": _csrf(setup)},
    ).json()["id"]
    _login(setup, employee_user.login_id, "TestPass12345!")
    claim_id = uuid.UUID(
        setup.post(
            f"/api/v1/assignments/{aid}/receipt-claims",
            json={"input_currency": "usd", "input_amount": "20000.00"},
            headers={"X-CSRF-Token": _csrf(setup)},
        ).json()["id"]
    )
    _login(setup, sa_login, "SuperPass12345!")
    _complete_sa_mfa(db_session, super_admin)
    setup.post(
        f"/api/v1/assignments/{aid}/receipt-claims/{claim_id}/confirm",
        json={},
        headers={"X-CSRF-Token": _csrf(setup)},
    )
    tx = FinanceRepository().get_transaction_by_claim(db_session, claim_id)
    assert tx is not None
    db_session.delete(tx)
    db_session.commit()
    _login(setup, sa_login, "SuperPass12345!")
    _complete_sa_mfa(db_session, super_admin)
    sa_csrf = _csrf(setup)

    def run_backfill() -> int:
        client = parallel_client_factory()
        _copy_cookies(setup, client)
        r = client.post(
            "/api/v1/finance/backfill/receipt-claims",
            json={},
            headers={"X-CSRF-Token": sa_csrf},
        )
        if r.status_code != 200:
            return -1
        return r.json()["created"]

    with ThreadPoolExecutor(max_workers=5) as pool:
        created_counts = list(pool.map(lambda _: run_backfill(), range(5)))

    assert sum(c for c in created_counts if c > 0) >= 1
    assert (
        db_session.query(FinanceTransaction)
        .filter(FinanceTransaction.assignment_receipt_claim_id == claim_id)
        .count()
        == 1
    )


def test_linked_void_requires_sync_and_reopen(
    integration_client: TestClient,
    super_admin: User,
    employee_admin: User,
    employee_user: User,
    db_session: Session,
):
    from app.models.assignment import AssignmentReceiptClaim, ReceiptClaimStatus
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    aid = integration_client.post(
        "/api/v1/assignments",
        json={
            "title": "Void sync",
            "owner_user_id": str(employee_user.id),
            "amount_usd": "30000.00",
            "status": "in_progress",
        },
        headers={"X-CSRF-Token": _csrf(integration_client)},
    ).json()["id"]
    _login(integration_client, employee_user.login_id, "TestPass12345!")
    claim_id = integration_client.post(
        f"/api/v1/assignments/{aid}/receipt-claims",
        json={"input_currency": "usd", "input_amount": "10000.00"},
        headers={"X-CSRF-Token": _csrf(integration_client)},
    ).json()["id"]
    _login(integration_client, super_admin.login_id, "SuperPass12345!")
    _complete_sa_mfa(db_session, super_admin)
    integration_client.post(
        f"/api/v1/assignments/{aid}/receipt-claims/{claim_id}/confirm",
        json={},
        headers={"X-CSRF-Token": _csrf(integration_client)},
    )
    fin = FinanceRepository().get_transaction_by_claim(db_session, uuid.UUID(claim_id))
    assert fin is not None
    bad = integration_client.post(
        f"/api/v1/finance/transactions/{fin.id}/void",
        json={"void_reason": "test", "sync_receipt_claim": False},
        headers={"X-CSRF-Token": _csrf(integration_client)},
    )
    assert bad.status_code == 400
    ok = integration_client.post(
        f"/api/v1/finance/transactions/{fin.id}/void",
        json={"void_reason": "정정 필요", "sync_receipt_claim": True},
        headers={"X-CSRF-Token": _csrf(integration_client)},
    )
    assert ok.status_code == 200
    db_session.expire_all()
    claim = db_session.get(AssignmentReceiptClaim, uuid.UUID(claim_id))
    assert claim is not None
    assert claim.status == ReceiptClaimStatus.PENDING
    report = integration_client.get("/api/v1/finance/integrity/receipt-claims").json()
    assert report["issue_count"] == 0
