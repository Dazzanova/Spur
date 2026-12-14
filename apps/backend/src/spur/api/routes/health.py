from fastapi import APIRouter, HTTPException
from redis.asyncio import Redis
from sqlalchemy import text

from spur.core.config import get_settings
from spur.database.connection import engine

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def liveness() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def readiness() -> dict[str, str]:
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc
    redis = Redis.from_url(get_settings().redis_url, socket_connect_timeout=2)
    try:
        await redis.ping()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Redis is unavailable") from exc
    finally:
        await redis.close()
    return {"status": "ready", "database": "ok", "redis": "ok"}


@router.get("/api/v1/health")
async def api_health() -> dict[str, str]:
    return {"status": "ok", "service": "spur-api"}
