from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from spur.core.config import get_settings
from spur.database.connection import engine
from spur.services.faults.pool_pressure import PoolPressureManager

settings = get_settings()
manager = PoolPressureManager(engine, settings.database_pool_size, settings.database_max_overflow)
router = APIRouter(prefix="/admin/faults", tags=["local fault controls"])


class PoolPressureRequest(BaseModel):
    duration_seconds: int = Field(default=30, ge=1, le=120)


@router.get("")
async def pool_pressure_status() -> dict[str, int | bool | datetime | None]:
    return await manager.status()


@router.post("")
async def activate_pool_pressure(
    request: PoolPressureRequest,
) -> dict[str, int | datetime]:
    if not settings.fault_injection_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        expires_at = await manager.activate(request.duration_seconds)
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail="Could not acquire configured pool capacity"
        ) from exc
    return {
        "held_connections": settings.database_pool_size + settings.database_max_overflow,
        "expires_at": expires_at,
    }


@router.delete("")
async def deactivate_pool_pressure() -> dict[str, str]:
    if not settings.fault_injection_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    await manager.deactivate()
    return {"status": "inactive"}
