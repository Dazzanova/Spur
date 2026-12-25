import logging
import uuid

import httpx
from fastapi import APIRouter, HTTPException

from simulator.common.config import Settings
from simulator.common.faults.database_pool import DatabasePoolFault
from simulator.common.faults.models import ActiveFault, FaultActivation
from simulator.common.faults.registry import registry

logger = logging.getLogger(__name__)


async def _record_deployment(settings: Settings, active: ActiveFault) -> None:
    if settings.backend_url is None:
        return
    payload = {
        "deployment_id": f"sim-{uuid.uuid4()}",
        "service_name": settings.service_name,
        "previous_version": settings.service_version,
        "new_version": settings.regression_version,
        "environment": settings.environment,
        "occurred_at": active.activated_at.isoformat(),
        "source": "simulator",
        "attributes": {"reported_by": "payment-service-fault-control"},
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(2.0, connect=1.0)) as client:
            response = await client.post(
                f"{settings.backend_url.rstrip('/')}/api/v1/deployments", json=payload
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning(
            "Deployment evidence could not be recorded",
            extra={"service_name": settings.service_name, "error": str(exc)},
        )


def create_fault_router(
    settings: Settings, database_pool_fault: DatabasePoolFault | None = None
) -> APIRouter:
    router = APIRouter(prefix="/admin/faults", tags=["local fault controls"])

    def ensure_enabled() -> None:
        if not settings.fault_injection_enabled:
            raise HTTPException(status_code=404, detail="Not found")

    @router.get("")
    async def get_active_fault() -> dict[str, ActiveFault | None]:
        ensure_enabled()
        return {"active": await registry.current()}

    @router.post("")
    async def activate_fault(activation: FaultActivation) -> dict[str, ActiveFault]:
        ensure_enabled()
        if activation.kind == "checkout_db_pool_exhaustion":
            if settings.service_role != "checkout" or database_pool_fault is None:
                raise HTTPException(
                    status_code=409,
                    detail="Checkout database pool faults are only available on checkout",
                )
            active = await registry.activate(activation)
            try:
                await database_pool_fault.activate(active)
            except Exception as exc:
                await registry.deactivate()
                logger.exception("Could not reserve Checkout database connections")
                raise HTTPException(
                    status_code=503, detail="Checkout database pool fault could not be activated"
                ) from exc
            return {"active": active}
        if settings.service_role != "payment":
            raise HTTPException(
                status_code=409, detail="Payment faults can only be activated on payment"
            )
        active = await registry.activate(activation)
        if active.kind == "deployment_regression" and settings.backend_url:
            await _record_deployment(settings, active)
        return {"active": active}

    @router.delete("")
    async def deactivate_fault() -> dict[str, str]:
        ensure_enabled()
        if database_pool_fault is not None:
            await database_pool_fault.deactivate()
        await registry.deactivate()
        return {"status": "inactive"}

    return router
