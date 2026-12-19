import os

import pytest

from tests.db_guard import IntegrationDbGuardError, validate_integration_env


def test_rejects_missing_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TS3_INTEGRATION_TESTS", "1")
    monkeypatch.setenv("TS3_TEST_DB_MARKER", "ts3_test_isolated")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(IntegrationDbGuardError, match="DATABASE_URL"):
        validate_integration_env(None)


def test_rejects_production_db_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TS3_INTEGRATION_TESTS", "1")
    monkeypatch.setenv("TS3_TEST_DB_MARKER", "ts3_test_isolated")
    url = "postgresql+psycopg2://ts3:secret@db:5432/ts3"
    with pytest.raises(IntegrationDbGuardError, match="forbidden"):
        validate_integration_env(url)


def test_rejects_wrong_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TS3_INTEGRATION_TESTS", "1")
    monkeypatch.setenv("TS3_TEST_DB_MARKER", "ts3_test_isolated")
    url = "postgresql+psycopg2://ts3_test:secret@db:5432/ts3_test"
    with pytest.raises(IntegrationDbGuardError, match="host"):
        validate_integration_env(url)


def test_accepts_isolated_test_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TS3_INTEGRATION_TESTS", "1")
    monkeypatch.setenv("TS3_TEST_DB_MARKER", "ts3_test_isolated")
    url = "postgresql+psycopg2://ts3_test:secret@db_test:5432/ts3_test"
    assert validate_integration_env(url) == url


def test_rejects_wrong_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TS3_INTEGRATION_TESTS", "1")
    monkeypatch.setenv("TS3_TEST_DB_MARKER", "wrong")
    url = "postgresql+psycopg2://ts3_test:secret@db_test:5432/ts3_test"
    with pytest.raises(IntegrationDbGuardError, match="TS3_TEST_DB_MARKER"):
        validate_integration_env(url)
