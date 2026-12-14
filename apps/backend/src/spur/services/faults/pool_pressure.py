import asyncio
from datetime import UTC, datetime, timedelta
from typing import Protocol, cast

from prometheus_client import Gauge
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine


class PoolStats(Protocol):
    def checkedout(self) -> int: ...

    def overflow(self) -> int: ...


POOL_CAPACITY = Gauge("spur_database_pool_capacity", "Configured database connection pool capacity")
POOL_CHECKED_OUT = Gauge("spur_database_pool_checked_out", "Checked-out database connections")
POOL_OVERFLOW = Gauge("spur_database_pool_overflow", "Current database pool overflow connections")


class PoolPressureManager:
    def __init__(self, db_engine: AsyncEngine, pool_size: int, max_overflow: int) -> None:
        self._engine = db_engine
        self._capacity = pool_size + max_overflow
        self._connections: list[AsyncConnection] = []
        self._expires_at: datetime | None = None
        self._expiry_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        POOL_CAPACITY.set(self._capacity)
        self.refresh_metrics()

    @property
    def active(self) -> bool:
        return bool(self._connections)

    def refresh_metrics(self) -> None:
        pool = cast(PoolStats, self._engine.pool)
        POOL_CHECKED_OUT.set(pool.checkedout())
        POOL_OVERFLOW.set(pool.overflow())

    async def activate(self, duration_seconds: int) -> datetime:
        async with self._lock:
            await self._clear_locked()
            try:
                for _ in range(self._capacity):
                    connection = await self._engine.connect()
                    self._connections.append(connection)
            except Exception:
                await self._clear_connections()
                self.refresh_metrics()
                raise
            self._expires_at = datetime.now(UTC) + timedelta(seconds=duration_seconds)
            self._expiry_task = asyncio.create_task(self._expire_after(duration_seconds))
            self.refresh_metrics()
            return self._expires_at

    async def deactivate(self) -> None:
        async with self._lock:
            await self._clear_locked()
            self.refresh_metrics()

    async def status(self) -> dict[str, int | bool | datetime | None]:
        self.refresh_metrics()
        pool = cast(PoolStats, self._engine.pool)
        return {
            "active": self.active,
            "pool_capacity": self._capacity,
            "checked_out": pool.checkedout(),
            "overflow": pool.overflow(),
            "expires_at": self._expires_at,
        }

    async def _expire_after(self, duration_seconds: int) -> None:
        await asyncio.sleep(duration_seconds)
        await self.deactivate()

    async def _clear_locked(self) -> None:
        task = self._expiry_task
        self._expiry_task = None
        if task and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await self._clear_connections()
        self._expires_at = None

    async def _clear_connections(self) -> None:
        connections, self._connections = self._connections, []
        for connection in connections:
            await connection.close()
