from fastapi import APIRouter, HTTPException

from simulator.common.config import Settings
from simulator.common.faults.models import ActiveFault, FaultActivation
from simulator.common.faults.registry import registry


def create_fault_router(settings: Settings) -> APIRouter:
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
        if settings.service_role != "payment":
            raise HTTPException(status_code=409, detail="Faults can only be activated on payment")
        return {"active": await registry.activate(activation)}

    @router.delete("")
    async def deactivate_fault() -> dict[str, str]:
        ensure_enabled()
        await registry.deactivate()
        return {"status": "inactive"}

    return router
