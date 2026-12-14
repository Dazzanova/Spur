import asyncio

import pytest
from pydantic import ValidationError

from spur.api.routes.faults import PoolPressureRequest
from spur.services.faults.pool_pressure import PoolPressureManager


class FakePool:
    def checkedout(self) -> int:
        return 0

    def overflow(self) -> int:
        return 0


class FakeConnection:
    async def close(self) -> None:
        return None


class FakeEngine:
    pool = FakePool()

    async def connect(self) -> FakeConnection:
        return FakeConnection()


@pytest.mark.asyncio
async def test_pool_pressure_holds_capacity_then_releases() -> None:
    manager = PoolPressureManager(FakeEngine(), pool_size=3, max_overflow=1)  # type: ignore[arg-type]
    expires_at = await manager.activate(duration_seconds=5)
    status = await manager.status()
    assert status["active"] is True
    assert status["pool_capacity"] == 4
    assert status["expires_at"] == expires_at
    await manager.deactivate()
    assert (await manager.status())["active"] is False

    await manager.activate(duration_seconds=1)
    await asyncio.sleep(1.05)
    assert (await manager.status())["active"] is False


def test_pool_pressure_duration_is_bounded() -> None:
    with pytest.raises(ValidationError):
        PoolPressureRequest(duration_seconds=121)
