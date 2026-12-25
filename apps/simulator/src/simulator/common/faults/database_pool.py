from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncConnection

from simulator.common.database import CheckoutDatabase
from simulator.common.faults.models import ActiveFault

logger = logging.getLogger(__name__)


class DatabasePoolFault:
    """Holds real Checkout pool connections for a bounded fault window."""

    def __init__(self, database: CheckoutDatabase) -> None:
        self._database = database
        self._connections: list[AsyncConnection] = []
        self._expiry_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    async def activate(self, active_fault: ActiveFault) -> None:
        async with self._lock:
            await self._release_locked()
            self._connections = await self._database.reserve_connections(
                self._database.pool_capacity
            )
            capacity = len(self._connections)
            self._expiry_task = asyncio.create_task(self._expire(active_fault.duration_seconds))
            logger.info("Checkout database pool connections reserved", extra={"count": capacity})

    async def _expire(self, duration_seconds: int) -> None:
        try:
            await asyncio.sleep(duration_seconds)
            await self.deactivate()
        except asyncio.CancelledError:
            raise

    async def _release_locked(self) -> None:
        task, self._expiry_task = self._expiry_task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        connections, self._connections = self._connections, []
        if connections:
            await self._database.release_connections(connections)
            logger.info("Checkout database pool reservations released")

    async def deactivate(self) -> None:
        async with self._lock:
            await self._release_locked()
