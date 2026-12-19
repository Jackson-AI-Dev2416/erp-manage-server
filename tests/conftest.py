import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import get_db
from app.main import app
from tests.db_guard import IntegrationDbGuardError, validate_integration_env, validate_live_database


def pytest_configure(config: pytest.Config) -> None:
    if os.getenv("TS3_INTEGRATION_TESTS", "0") != "1":
        return
    try:
        validate_integration_env(os.getenv("DATABASE_URL"))
    except IntegrationDbGuardError as exc:
        pytest.exit(f"Integration DB guard: {exc}", returncode=2)


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(scope="session")
def pg_engine() -> Generator[Engine, None, None]:
    if os.getenv("TS3_INTEGRATION_TESTS", "0") != "1":
        pytest.skip("Set TS3_INTEGRATION_TESTS=1 for integration tests")
    url = validate_integration_env(os.getenv("DATABASE_URL"))
    engine = create_engine(url, pool_pre_ping=True)
    with engine.connect() as conn:
        validate_live_database(conn)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(pg_engine: Engine) -> Generator[Session, None, None]:
    SessionLocal = sessionmaker(bind=pg_engine)
    session = SessionLocal()
    with session.bind.connect() as conn:
        validate_live_database(conn)
    yield session
    session.close()


@pytest.fixture(autouse=True)
def _cleanup_scoped_test_rows(request: pytest.FixtureRequest) -> Generator[None, None, None]:
    if os.getenv("TS3_INTEGRATION_TESTS", "0") != "1":
        yield
        return
    if "integration_client" not in request.fixturenames and (
        "parallel_client_factory" not in request.fixturenames
    ):
        yield
        return
    yield
    engine: Engine = request.getfixturevalue("pg_engine")
    with engine.begin() as conn:
        validate_live_database(conn)
        conn.execute(
            text(
                """
                DELETE FROM user_sessions
                WHERE user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM user_totp_recovery_codes
                WHERE user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(text("DELETE FROM login_attempts"))
        conn.execute(text("DELETE FROM totp_attempts"))
        conn.execute(
            text(
                """
                DELETE FROM audit_events
                WHERE actor_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                OR target_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM allowance_payments
                WHERE employee_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM company_assets
                WHERE finance_transaction_id IN (
                    SELECT id FROM finance_transactions
                    WHERE created_by_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                    OR assignment_receipt_claim_id IN (
                        SELECT id FROM assignment_receipt_claims
                        WHERE assignment_id IN (
                            SELECT id FROM assignments
                            WHERE owner_user_id IN (
                                SELECT id FROM users
                                WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                            )
                        )
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM finance_transaction_revisions
                WHERE transaction_id IN (
                    SELECT id FROM finance_transactions
                    WHERE created_by_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                    OR assignment_receipt_claim_id IN (
                        SELECT arc.id FROM assignment_receipt_claims arc
                        JOIN assignments a ON a.id = arc.assignment_id
                        WHERE a.owner_user_id IN (
                            SELECT id FROM users
                            WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                        )
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM finance_audit_events
                WHERE actor_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                OR transaction_id IN (
                    SELECT id FROM finance_transactions
                    WHERE created_by_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM finance_transactions
                WHERE created_by_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                OR assignment_receipt_claim_id IN (
                    SELECT arc.id FROM assignment_receipt_claims arc
                    JOIN assignments a ON a.id = arc.assignment_id
                    WHERE a.owner_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM assignment_status_history
                WHERE assignment_id IN (
                    SELECT id FROM assignments
                    WHERE owner_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                    OR created_by_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM assignment_owner_history
                WHERE assignment_id IN (
                    SELECT id FROM assignments
                    WHERE owner_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM assignment_audit_events
                WHERE assignment_id IN (
                    SELECT id FROM assignments
                    WHERE owner_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                OR actor_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM assignment_receipt_claims
                WHERE assignment_id IN (
                    SELECT id FROM assignments
                    WHERE owner_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                OR claimed_by_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM assignments
                WHERE owner_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                OR created_by_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM employee_profile_audit
                WHERE profile_id IN (
                    SELECT id FROM employee_profiles
                    WHERE user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM employee_profile_sensitive
                WHERE profile_id IN (
                    SELECT id FROM employee_profiles
                    WHERE user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM employee_profiles
                WHERE user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM notifications
                WHERE user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM announcement_reads
                WHERE user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM announcement_revisions
                WHERE announcement_id IN (
                    SELECT id FROM announcements
                    WHERE created_by_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM announcements
                WHERE created_by_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM calendar_audit_events
                WHERE actor_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(text("DELETE FROM backup_runs"))
        conn.execute(
            text(
                """
                DELETE FROM calendar_reminder_deliveries
                WHERE series_event_id IN (
                    SELECT id FROM calendar_events
                    WHERE created_by_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                OR user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM calendar_event_exceptions
                WHERE series_event_id IN (
                    SELECT id FROM calendar_events
                    WHERE created_by_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM calendar_event_participants
                WHERE user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM calendar_events
                WHERE created_by_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                OR assignment_id IN (
                    SELECT id FROM assignments
                    WHERE owner_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM chat_audit_events
                WHERE actor_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM chat_file_transfer_recipients
                WHERE recipient_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                OR transfer_id IN (
                    SELECT id FROM chat_file_transfers
                    WHERE sender_user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM chat_file_transfers
                WHERE sender_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                OR room_id IN (
                    SELECT cr.id FROM chat_rooms cr
                    JOIN chat_room_members m ON m.room_id = cr.id
                    WHERE m.user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM chat_message_read_states
                WHERE user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM chat_messages
                WHERE sender_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                OR room_id IN (
                    SELECT m.room_id FROM chat_room_members m
                    WHERE m.user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM chat_room_members
                WHERE user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                DELETE FROM chat_rooms
                WHERE created_by_user_id IN (
                    SELECT id FROM users
                    WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                )
                OR id IN (
                    SELECT room_id FROM chat_room_members
                    WHERE user_id IN (
                        SELECT id FROM users
                        WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                "DELETE FROM users WHERE login_id LIKE 'test_%' OR login_id LIKE 'super_%'"
            )
        )


@pytest.fixture
def integration_client(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> TestClient:
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    get_settings.cache_clear()
