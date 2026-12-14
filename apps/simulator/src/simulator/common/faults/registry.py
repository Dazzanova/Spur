import asyncio
from datetime import UTC, datetime

from simulator.common.faults.models import ActiveFault, FaultActivation, make_active_fault


class FaultRegistry:
    def __init__(self) -> None:
        self._active: ActiveFault | None = None
        self._lock = asyncio.Lock()

    async def activate(self, activation: FaultActivation) -> ActiveFault:
        async with self._lock:
            self._active = make_active_fault(activation)
            return self._active

    async def current(self) -> ActiveFault | None:
        async with self._lock:
            if self._active and self._active.expires_at <= datetime.now(UTC):
                self._active = None
            return self._active

    async def deactivate(self) -> ActiveFault | None:
        async with self._lock:
            active, self._active = self._active, None
            return active

    async def expire_loop(self, interval_seconds: float = 0.5) -> None:
        while True:
            await self.current()
            await asyncio.sleep(interval_seconds)


registry = FaultRegistry()
