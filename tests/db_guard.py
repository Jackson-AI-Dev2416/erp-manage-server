"""Guards integration tests from touching the production ts3 database."""

from __future__ import annotations

import os
import sys
from urllib.parse import unquote, urlparse

ALLOWED_DATABASE_NAMES = frozenset({"ts3_test"})
FORBIDDEN_DATABASE_NAMES = frozenset({"ts3"})
REQUIRED_TEST_DB_MARKER = "ts3_test_isolated"
REQUIRED_DB_HOST = "db_test"


class IntegrationDbGuardError(RuntimeError):
    pass


def _database_name_from_url(database_url: str) -> str:
    parsed = urlparse(database_url)
    path = (parsed.path or "").lstrip("/")
    if not path:
        raise IntegrationDbGuardError("DATABASE_URL has no database name in path")
    return unquote(path.split("?")[0])


def _host_from_url(database_url: str) -> str:
    parsed = urlparse(database_url)
    return (parsed.hostname or "").lower()


def validate_integration_env(database_url: str | None) -> str:
    if os.getenv("TS3_INTEGRATION_TESTS", "0") != "1":
        raise IntegrationDbGuardError(
            "TS3_INTEGRATION_TESTS=1 is required for integration tests"
        )
    marker = os.getenv("TS3_TEST_DB_MARKER", "")
    if marker != REQUIRED_TEST_DB_MARKER:
        raise IntegrationDbGuardError(
            f"TS3_TEST_DB_MARKER must be '{REQUIRED_TEST_DB_MARKER}'"
        )
    if not database_url or not database_url.strip():
        raise IntegrationDbGuardError(
            "DATABASE_URL environment variable is required for integration tests"
        )
    url = database_url.strip()
    if "postgresql" not in url:
        raise IntegrationDbGuardError("DATABASE_URL must be a PostgreSQL URL")

    db_name = _database_name_from_url(url)
    if db_name in FORBIDDEN_DATABASE_NAMES:
        raise IntegrationDbGuardError(
            f"Refusing to run integration tests against forbidden database '{db_name}'"
        )
    if db_name not in ALLOWED_DATABASE_NAMES:
        raise IntegrationDbGuardError(
            f"Database '{db_name}' is not in allowed test databases: {sorted(ALLOWED_DATABASE_NAMES)}"
        )

    host = _host_from_url(url)
    if host != REQUIRED_DB_HOST:
        raise IntegrationDbGuardError(
            f"Integration DATABASE_URL host must be '{REQUIRED_DB_HOST}', got '{host or '(empty)'}'"
        )
    return url


def validate_live_database(connection, expected_name: str = "ts3_test") -> None:
    from sqlalchemy import text

    row = connection.execute(text("SELECT current_database()")).scalar()
    if row != expected_name:
        raise IntegrationDbGuardError(
            f"current_database() is '{row}', expected '{expected_name}'"
        )


def main() -> int:
    try:
        validate_integration_env(os.getenv("DATABASE_URL"))
    except IntegrationDbGuardError as exc:
        print(f"Integration DB guard failed: {exc}", file=sys.stderr)
        return 1
    print("Integration DB guard: environment checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
