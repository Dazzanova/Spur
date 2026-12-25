import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from prometheus_client import Counter, Histogram
from pydantic import BaseModel, Field

from simulator.common.config import Settings
from simulator.common.database import CheckoutDatabase
from simulator.common.faults.controller import create_fault_router
from simulator.common.faults.database_pool import DatabasePoolFault
from simulator.common.faults.policies import apply_payment_policy
from simulator.common.faults.registry import registry
from simulator.common.observability import configure_observability

settings = Settings()
logger = logging.getLogger(__name__)
checkout_database = CheckoutDatabase(settings)
database_pool_fault = DatabasePoolFault(checkout_database)
payment_requests = Counter(
    "spur_payment_requests_total", "Payment requests by HTTP status", ["status_code"]
)
payment_duration = Histogram(
    "spur_payment_request_duration_seconds", "Payment request duration in seconds"
)


class CheckoutRequest(BaseModel):
    order_id: str = Field(default="demo-order-001", min_length=1)
    sku: str = Field(default="spur-demo-item", min_length=1)
    quantity: int = Field(default=1, gt=0)
    amount: float = Field(default=42.50, ge=0)


class ChargeRequest(BaseModel):
    order_id: str = Field(min_length=1)
    amount: float = Field(ge=0)


class ReserveRequest(BaseModel):
    order_id: str = Field(min_length=1)
    sku: str = Field(min_length=1)
    quantity: int = Field(gt=0)


async def call_service(
    url: str, path: str, payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
            response = (
                await client.post(f"{url}{path}", json=payload)
                if payload
                else await client.get(f"{url}{path}")
            )
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                raise HTTPException(
                    status_code=502, detail="Downstream service returned invalid JSON"
                )
            return result
    except (httpx.TimeoutException, httpx.ConnectError) as exc:
        logger.exception("Downstream service unavailable", extra={"url": url})
        raise HTTPException(status_code=503, detail="A downstream service is unavailable") from exc
    except httpx.HTTPStatusError as exc:
        logger.exception(
            "Downstream service returned an error",
            extra={"url": url, "status_code": exc.response.status_code},
        )
        raise HTTPException(
            status_code=502, detail="A downstream service returned an error"
        ) from exc


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_observability(
        app,
        settings.service_name,
        settings.otel_exporter_otlp_endpoint,
        settings.log_level,
        settings.telemetry_enabled,
        settings.metrics_port,
    )
    if settings.service_role == "checkout":
        await checkout_database.start()
    logger.info("Simulator service started", extra={"role": settings.service_role})
    expiry_task = asyncio.create_task(registry.expire_loop())
    try:
        yield
    finally:
        expiry_task.cancel()
        await asyncio.gather(expiry_task, return_exceptions=True)
        await database_pool_fault.deactivate()
        await registry.deactivate()
        if settings.service_role == "checkout":
            await checkout_database.close()


app = FastAPI(title=settings.service_name, lifespan=lifespan)
if (
    settings.fault_injection_enabled
    and settings.environment.lower() in {"development", "test"}
    and settings.service_role in {"payment", "checkout"}
):
    app.include_router(create_fault_router(settings, database_pool_fault))


@app.get("/health/live")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": settings.service_name}


@app.get("/health/ready")
async def readiness() -> dict[str, str]:
    if settings.service_role == "checkout" and not await checkout_database.ready():
        raise HTTPException(status_code=503, detail="Checkout database is unavailable")
    return {"status": "ready", "service": settings.service_name}


@app.post("/checkout")
async def checkout(request: CheckoutRequest) -> dict[str, Any]:
    if settings.service_role == "gateway":
        return await call_service(settings.checkout_url, "/checkout", request.model_dump())
    if settings.service_role == "checkout":
        try:
            await checkout_database.record_checkout(
                request.order_id, request.sku, request.quantity, request.amount
            )
        except Exception as exc:
            logger.exception("Checkout database operation failed")
            raise HTTPException(status_code=503, detail="Checkout database is unavailable") from exc
        payment, inventory = await asyncio.gather(
            call_service(
                settings.payment_url,
                "/charge",
                {"order_id": request.order_id, "amount": request.amount},
            ),
            call_service(
                settings.inventory_url,
                "/reserve",
                {"order_id": request.order_id, "sku": request.sku, "quantity": request.quantity},
            ),
        )
        return {
            "order_id": request.order_id,
            "status": "confirmed",
            "payment": payment,
            "inventory": inventory,
        }
    raise HTTPException(status_code=404, detail="Checkout is not available on this service")


@app.post("/charge")
async def charge(payload: ChargeRequest) -> dict[str, str]:
    if settings.service_role != "payment":
        raise HTTPException(status_code=404, detail="Payment is not available on this service")
    started = asyncio.get_running_loop().time()
    try:
        await apply_payment_policy(await registry.current())
    except HTTPException as exc:
        payment_requests.labels(status_code=str(exc.status_code)).inc()
        payment_duration.observe(asyncio.get_running_loop().time() - started)
        raise
    payment_requests.labels(status_code="200").inc()
    payment_duration.observe(asyncio.get_running_loop().time() - started)
    return {"status": "approved", "transaction_id": f"txn-{payload.order_id}"}


@app.post("/reserve")
async def reserve(payload: ReserveRequest) -> dict[str, Any]:
    if settings.service_role != "inventory":
        raise HTTPException(status_code=404, detail="Inventory is not available on this service")
    return {"status": "reserved", "sku": payload.sku, "quantity": payload.quantity}
