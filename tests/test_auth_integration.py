import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password, hash_session_token
from app.models.session import UserSession
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository

pytestmark = pytest.mark.skipif(
    os.getenv("TS3_INTEGRATION_TESTS", "0") != "1",
    reason="Set TS3_INTEGRATION_TESTS=1 with migrated PostgreSQL",
)


@pytest.fixture
def active_user(db_session: Session) -> User:
    repo = AuthRepository()
    login_id = f"test_{uuid.uuid4().hex[:10]}"
    user = repo.create_user(
        db_session,
        login_id=login_id,
        display_name="Test User",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    return user


def _csrf(client: TestClient) -> str:
    r = client.get("/api/v1/auth/csrf")
    assert r.status_code == 200
    return client.cookies.get("ts3_csrf") or r.json()["csrf_token"]


def _login(client: TestClient, login_id: str, password: str, headers: dict | None = None):
    csrf = _csrf(client)
    h = {"X-CSRF-Token": csrf, **(headers or {})}
    return client.post(
        "/api/v1/auth/login",
        json={"login_id": login_id, "password": password},
        headers=h,
    )


def test_login_success(integration_client: TestClient, active_user: User) -> None:
    r = _login(integration_client, active_user.login_id, "TestPass12345!")
    assert r.status_code == 200
    assert r.json()["login_id"] == active_user.login_id
    assert r.json()["mfa_complete"] is True
    assert "ts3_session" in r.headers.get("set-cookie", "")
    assert "HttpOnly" in r.headers.get("set-cookie", "")


def test_second_login_does_not_invalidate_first_session(
    integration_client: TestClient, active_user: User
) -> None:
    r1 = _login(integration_client, active_user.login_id, "TestPass12345!")
    assert r1.status_code == 200
    session_a = integration_client.cookies.get("ts3_session")
    assert session_a

    from app.main import app

    with TestClient(app) as client_b:
        r2 = _login(client_b, active_user.login_id, "TestPass12345!")
        assert r2.status_code == 200
        session_b = client_b.cookies.get("ts3_session")
        assert session_b
        assert session_b != session_a

    me = integration_client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["login_id"] == active_user.login_id


def test_login_wrong_password(integration_client: TestClient, active_user: User) -> None:
    r = _login(integration_client, active_user.login_id, "wrong")
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid login credentials."


def test_login_unknown_user(integration_client: TestClient) -> None:
    r = _login(integration_client, "nobody", "TestPass12345!")
    assert r.status_code == 401


def test_login_requires_csrf(integration_client: TestClient, active_user: User) -> None:
    r = integration_client.post(
        "/api/v1/auth/login",
        json={"login_id": active_user.login_id, "password": "TestPass12345!"},
    )
    assert r.status_code == 403


def test_password_stored_hashed(
    integration_client: TestClient, db_session: Session, active_user: User
) -> None:
    row = db_session.get(User, active_user.id)
    assert row is not None
    assert row.password_hash != "TestPass12345!"
    assert row.password_hash.startswith("$argon2")


def test_logout_invalidates_session(
    integration_client: TestClient, active_user: User, db_session: Session
) -> None:
    login = _login(integration_client, active_user.login_id, "TestPass12345!")
    assert login.status_code == 200
    csrf = integration_client.cookies.get("ts3_csrf")
    r = integration_client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": csrf or ""},
    )
    assert r.status_code == 204
    me = integration_client.get("/api/v1/auth/me")
    assert me.status_code == 401


def test_expired_session_blocked(
    integration_client: TestClient, active_user: User, db_session: Session
) -> None:
    _login(integration_client, active_user.login_id, "TestPass12345!")
    settings = get_settings()
    token = integration_client.cookies.get("ts3_session")
    assert token
    token_hash = hash_session_token(token, settings.secret_key)
    sess = db_session.query(UserSession).filter_by(session_token_hash=token_hash).one()
    sess.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db_session.commit()
    me = integration_client.get("/api/v1/auth/me")
    assert me.status_code == 401


def test_inactive_user_blocked(
    integration_client: TestClient, active_user: User, db_session: Session
) -> None:
    active_user.is_active = False
    db_session.commit()
    r = _login(integration_client, active_user.login_id, "TestPass12345!")
    assert r.status_code == 401


def test_me_requires_auth(integration_client: TestClient) -> None:
    assert integration_client.get("/api/v1/auth/me").status_code == 401


def test_csrf_on_logout(integration_client: TestClient, active_user: User) -> None:
    _login(integration_client, active_user.login_id, "TestPass12345!")
    r = integration_client.post("/api/v1/auth/logout")
    assert r.status_code == 403


def test_rate_limit(integration_client: TestClient, active_user: User) -> None:
    for _ in range(6):
        _login(integration_client, active_user.login_id, "bad")
    r = _login(integration_client, active_user.login_id, "bad")
    assert r.status_code == 429


def test_super_admin_untrusted_xff_not_loopback(
    integration_client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core import network as net

    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    monkeypatch.setattr(net, "peer_address", lambda request: "203.0.113.50")
    monkeypatch.setattr(net, "is_trusted_proxy_peer", lambda peer, settings: False)
    repo = AuthRepository()
    lid = f"super_{uuid.uuid4().hex[:8]}"
    repo.create_user(
        db_session,
        login_id=lid,
        display_name="SA",
        password_hash=hash_password("SuperPass12345!"),
        role=UserRole.SUPER_ADMIN,
    )
    db_session.commit()
    r = _login(
        integration_client,
        lid,
        "SuperPass12345!",
        headers={"X-Forwarded-For": "127.0.0.1"},
    )
    assert r.status_code == 403


def test_health_regression(integration_client: TestClient) -> None:
    r = integration_client.get("/api/v1/health")
    assert r.status_code == 200
    assert "password" not in r.text.lower()


def test_no_public_user_registration_unauthenticated(integration_client: TestClient) -> None:
    csrf = _csrf(integration_client)
    r = integration_client.post(
        "/api/v1/users",
        json={
            "login_id": "hacker",
            "display_name": "x",
            "password": "TestPass12345!",
            "role": "EMPLOYEE",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 401
