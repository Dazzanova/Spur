import os

os.environ["TELEMETRY_ENABLED"] = "false"

from fastapi.testclient import TestClient

from spur.main import app


def test_liveness_does_not_require_dependencies() -> None:
    with TestClient(app) as client:
        response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_api_health() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["service"] == "spur-api"
