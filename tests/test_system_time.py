import re

from fastapi.testclient import TestClient

UTC_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$"
)


def test_system_time_format(client: TestClient) -> None:
    response = client.get("/api/v1/system/time")
    assert response.status_code == 200
    data = response.json()
    assert UTC_PATTERN.match(data["utc"])
    assert data["company_timezone"] == "Asia/Seoul"
    assert "T" in data["company_local"]
    assert "+09:00" in data["company_local"] or data["company_local"].endswith("Z")
    assert "password" not in response.text.lower()
    assert "secret" not in response.text.lower()


def test_system_time_utc_and_local_consistent(client: TestClient) -> None:
    from datetime import datetime, timezone

    response = client.get("/api/v1/system/time")
    data = response.json()
    utc = datetime.fromisoformat(data["utc"].replace("Z", "+00:00"))
    local = datetime.fromisoformat(data["company_local"])
    assert abs((local.astimezone(timezone.utc) - utc).total_seconds()) < 2
