from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from simulator.common.config import Settings
from simulator.common.database import CheckoutDatabase
from simulator.common.faults.database_pool import DatabasePoolFault
from simulator.common.faults.models import ActiveFault


@pytest.mark.asyncio
async def test_checkout_pool_saturation_and_recovery_against_postgres() -> None:
    database_url = os.environ.get("SIMULATOR_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("set SIMULATOR_TEST_DATABASE_URL to run PostgreSQL pool integration test")

    settings = Settings(
        _env_file=None,
        database_url=database_url,
        database_pool_size=1,
        database_max_overflow=0,
        database_pool_timeout_seconds=0.2,
    )
    database = CheckoutDatabase(settings)
    fault = DatabasePoolFault(database)
    await database.start()
    try:
        await database.record_checkout(f"warmup-{uuid.uuid4()}", "test-sku", 1, 5.0)
        active = ActiveFault(
            kind="checkout_db_pool_exhaustion",
            duration_seconds=10,
            latency_ms=None,
            activated_at=datetime.now(UTC),
            expires_at=datetime.now(UTC),
        )
        await fault.activate(active)
        with pytest.raises(PoolTimeoutError):
            await database.record_checkout(f"blocked-{uuid.uuid4()}", "test-sku", 1, 5.0)

        await fault.deactivate()
        assert await database.ready()
        await database.record_checkout(f"recovered-{uuid.uuid4()}", "test-sku", 1, 5.0)
    finally:
        await fault.deactivate()
        await database.close()
