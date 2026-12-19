import os

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.skipif(
    os.getenv("TS3_INTEGRATION_TESTS", "0") != "1",
    reason="Set TS3_INTEGRATION_TESTS=1",
)


def test_health_response_has_no_secrets(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.text.lower()
    for token in ("secret_key", "password", "encryption_key", "backup_encryption"):
        assert token not in body


def test_system_time_has_no_secrets(client: TestClient) -> None:
    r = client.get("/api/v1/system/time")
    assert r.status_code == 200
    body = r.text.lower()
    assert "secret" not in body
    assert "password" not in body
