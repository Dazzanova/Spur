import asyncio
import time

from fastapi.testclient import TestClient

from simulator.common.faults.models import FaultActivation
from simulator.common.faults.registry import FaultRegistry
from simulator.main import app


def test_payment_latency_is_bounded_and_reversible() -> None:
    with TestClient(app) as client:
        activated = client.post(
            "/admin/faults",
            json={"kind": "payment_latency", "duration_seconds": 5, "latency_ms": 120},
        )
        assert activated.status_code == 200
        started = time.perf_counter()
        response = client.post("/charge", json={"order_id": "test", "amount": 1})
        elapsed = time.perf_counter() - started
        assert response.status_code == 200
        assert elapsed >= 0.1
        assert client.delete("/admin/faults").status_code == 200
        started = time.perf_counter()
        response = client.post("/charge", json={"order_id": "test", "amount": 1})
        assert response.status_code == 200
        assert time.perf_counter() - started < 0.1


def test_deployment_regression_returns_service_error() -> None:
    with TestClient(app) as client:
        assert (
            client.post(
                "/admin/faults", json={"kind": "deployment_regression", "duration_seconds": 5}
            ).status_code
            == 200
        )
        response = client.post("/charge", json={"order_id": "test", "amount": 1})
        assert response.status_code == 503
        assert client.delete("/admin/faults").status_code == 200
        assert client.post("/charge", json={"order_id": "test", "amount": 1}).status_code == 200


def test_fault_registry_expiry_clears_active_fault() -> None:
    async def scenario() -> None:
        registry = FaultRegistry()
        await registry.activate(FaultActivation(kind="payment_latency", duration_seconds=1))
        assert await registry.current() is not None
        await asyncio.sleep(1.05)
        assert await registry.current() is None

    asyncio.run(scenario())
