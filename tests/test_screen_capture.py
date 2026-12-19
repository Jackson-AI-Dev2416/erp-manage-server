import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


def test_screen_capture_policy_requires_auth(client: TestClient):
    r = client.get("/api/v1/screen-captures/policy")
    assert r.status_code in (401, 403)


def test_admin_screen_captures_forbidden_for_anonymous(client: TestClient):
    r = client.get("/api/v1/admin/screen-captures/users")
    assert r.status_code in (401, 403)
