import os
from typing import Any

os.environ["TELEMETRY_ENABLED"] = "false"

from fastapi.testclient import TestClient

from simulator.main import app, checkout_database, settings


def test_health_endpoint() -> None:
    with TestClient(app) as client:
        response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_checkout_calls_payment_and_inventory(monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "service_role", "checkout")
    calls: list[str] = []

    async def noop_database_lifecycle() -> None:
        return None

    async def fake_record_checkout(*_: Any) -> None:
        return None

    monkeypatch.setattr(checkout_database, "start", noop_database_lifecycle)
    monkeypatch.setattr(checkout_database, "close", noop_database_lifecycle)
    monkeypatch.setattr(checkout_database, "record_checkout", fake_record_checkout)

    async def fake_call_service(
        url: str, path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        del payload
        calls.append(f"{url}{path}")
        return {"status": "ok"}

    monkeypatch.setattr("simulator.main.call_service", fake_call_service)
    with TestClient(app) as client:
        response = client.post("/checkout", json={"order_id": "test-order"})

    assert response.status_code == 200
    assert response.json()["status"] == "confirmed"
    assert set(calls) == {"http://localhost:8082/charge", "http://localhost:8083/reserve"}
