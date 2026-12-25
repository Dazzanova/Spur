from __future__ import annotations

import asyncio
import logging
import uuid
from time import perf_counter

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from prometheus_client import Counter, Gauge, Histogram
from sqlalchemy import Column, DateTime, Float, Integer, MetaData, String, Table, func, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from simulator.common.config import Settings

logger = logging.getLogger(__name__)

pool_checked_out = Gauge(
    "spur_simulator_database_pool_checked_out",
    "Checked-out connections in the Checkout Service application pool",
)
pool_capacity = Gauge(
    "spur_simulator_database_pool_capacity",
    "Maximum connections in the Checkout Service application pool",
)
pool_waiting = Gauge(
    "spur_simulator_database_pool_waiting_requests",
    "Checkout requests waiting to acquire an application database connection",
)
acquisition_duration = Histogram(
    "spur_simulator_database_connection_acquisition_seconds",
    "Time spent acquiring a Checkout Service application database connection",
)
database_operations = Counter(
    "spur_simulator_database_operations_total",
    "Checkout Service database operations by outcome",
    ["operation", "status"],
)

metadata = MetaData(schema="simulator_app")
checkout_records = Table(
    "checkout_records",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("order_id", String(200), nullable=False, index=True),
    Column("sku", String(200), nullable=False),
    Column("quantity", Integer, nullable=False),
    Column("amount", Float, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)


class CheckoutDatabase:
    """Checkout's isolated application pool and real order-record operation."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._engine: AsyncEngine | None = None
        self._pool_capacity = settings.database_pool_size + settings.database_max_overflow

    @property
    def pool_capacity(self) -> int:
        return self._pool_capacity

    @property
    def engine(self) -> AsyncEngine:
        if self._engine is None:
            raise RuntimeError("Checkout database is not initialized")
        return self._engine

    async def start(self) -> None:
        if not self._settings.database_url:
            raise RuntimeError("SIMULATOR_DATABASE_URL is required by the Checkout Service")
        self._engine = create_async_engine(
            self._settings.database_url,
            pool_size=self._settings.database_pool_size,
            max_overflow=self._settings.database_max_overflow,
            pool_timeout=self._settings.database_pool_timeout_seconds,
            pool_pre_ping=True,
        )
        async with self._engine.begin() as connection:
            await connection.execute(text("CREATE SCHEMA IF NOT EXISTS simulator_app"))
            await connection.run_sync(metadata.create_all)
        pool_capacity.set(self._pool_capacity)
        self._refresh_checked_out()

    def _refresh_checked_out(self) -> None:
        if self._engine is not None:
            checkedout = getattr(self._engine.sync_engine.pool, "checkedout", None)
            if callable(checkedout):
                pool_checked_out.set(int(checkedout()))

    async def ready(self) -> bool:
        if self._engine is None:
            return False
        try:
            async with self._engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            return True
        except Exception:
            logger.exception("Checkout database readiness check failed")
            return False

    async def record_checkout(self, order_id: str, sku: str, quantity: int, amount: float) -> None:
        tracer = trace.get_tracer("spur.simulator.checkout.database")
        with tracer.start_as_current_span("db.checkout_records.insert") as span:
            span.set_attribute("db.system", "postgresql")
            span.set_attribute("db.namespace", "simulator_app")
            span.set_attribute("db.operation.name", "INSERT")
            span.set_attribute("db.collection.name", "checkout_records")
            pool_waiting.inc()
            waiting = True
            started = perf_counter()
            try:
                async with self.engine.connect() as connection:
                    acquisition_duration.observe(perf_counter() - started)
                    pool_waiting.dec()
                    waiting = False
                    self._refresh_checked_out()
                    span.add_event("database.connection.acquired")
                    await connection.execute(
                        checkout_records.insert().values(
                            id=uuid.uuid4().hex,
                            order_id=order_id,
                            sku=sku,
                            quantity=quantity,
                            amount=amount,
                        )
                    )
                    await connection.commit()
                database_operations.labels(operation="insert_checkout", status="success").inc()
                span.set_status(Status(StatusCode.OK))
            except Exception as exc:
                acquisition_duration.observe(perf_counter() - started)
                database_operations.labels(operation="insert_checkout", status="error").inc()
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, "checkout database operation failed"))
                raise
            finally:
                if waiting:
                    pool_waiting.dec()
                self._refresh_checked_out()

    async def reserve_connections(self, count: int) -> list[AsyncConnection]:
        if not 1 <= count <= self._pool_capacity:
            raise ValueError("reservation count must fit within the configured pool")
        held: list[AsyncConnection] = []
        try:
            for _ in range(count):
                connection = await asyncio.wait_for(
                    self.engine.connect(),
                    timeout=self._settings.database_pool_timeout_seconds,
                )
                held.append(connection)
                self._refresh_checked_out()
            return held
        except Exception:
            for connection in held:
                await connection.close()
            self._refresh_checked_out()
            raise

    async def release_connections(self, connections: list[AsyncConnection]) -> None:
        for connection in connections:
            try:
                await connection.close()
            except Exception:
                logger.exception("Failed to release a reserved Checkout database connection")
        self._refresh_checked_out()

    async def close(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            pool_checked_out.set(0)
