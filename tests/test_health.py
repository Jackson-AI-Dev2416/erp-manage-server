from unittest.mock import patch

from fastapi.testclient import TestClient


def test_health_ok(client: TestClient) -> None:
    with patch(
        "app.modules.system.repository.SystemRepository.is_database_healthy",
        return_value=True,
    ):
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"
    assert data["phase"] == "1-A"
    body = response.text.lower()
    assert "password" not in body
    assert "database_url" not in body
    assert "postgresql" not in body


def test_health_db_disconnected(client: TestClient) -> None:
    with patch(
        "app.modules.system.repository.SystemRepository.is_database_healthy",
        return_value=False,
    ):
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "degraded"
    assert data["database"] == "disconnected"
