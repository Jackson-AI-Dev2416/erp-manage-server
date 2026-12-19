import os
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.backup_run import BackupRunKind, BackupRunStatus
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository
from app.modules.ops.backup_service import BackupService
from app.modules.ops.restore_service import RestoreService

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


def test_backup_encrypt_and_validate(db_session: Session) -> None:
    svc = BackupService(get_settings())
    run = svc.create_backup(db_session, BackupRunKind.MANUAL)
    assert run.status == BackupRunStatus.SUCCESS
    assert run.content_sha256
    plain = svc.read_decrypted_dump(run)
    assert len(plain) > 100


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


def test_backup_api_rbac(
    integration_client: TestClient,
    super_admin: User,
    employee_admin: User,
    db_session: Session,
) -> None:
    from tests.test_phase1b2_integration import _login_sa

    _login_sa(integration_client, super_admin)
    assert integration_client.get("/api/v1/ops/backups").status_code == 200
    integration_client.cookies.clear()
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    assert integration_client.get("/api/v1/ops/backups").status_code == 200


def test_restore_to_isolated_database(db_session: Session, pg_engine) -> None:
    settings = get_settings()
    backup = BackupService(settings)
    run = backup.create_backup(db_session, BackupRunKind.MANUAL)
    assert run.status == BackupRunStatus.SUCCESS
    restore_db = f"ts3_restore_{uuid.uuid4().hex[:8]}"
    with pg_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(f'CREATE DATABASE "{restore_db}"'))
    url = settings.database_url.rsplit("/", 1)[0] + f"/{restore_db}"
    restore = RestoreService(settings, backup)
    sa = User(
        id=uuid.uuid4(),
        login_id="sa",
        display_name="SA",
        password_hash="x",
        role=UserRole.SUPER_ADMIN,
    )
    sa.password_hash = hash_password("SuperPass12345!")
    result = restore.restore(
        db_session,
        sa,
        run,
        password="SuperPass12345!",
        confirm_phrase="TS3_RESTORE",
        ip="127.0.0.1",
        target_database_url=url,
    )
    assert result["ok"] is True
    with pg_engine.connect() as conn:
        assert conn.execute(text("SELECT to_regclass('users')")).scalar() == "users"
    with pg_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(f'DROP DATABASE "{restore_db}" WITH (FORCE)'))
