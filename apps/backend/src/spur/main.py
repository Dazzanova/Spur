import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from spur.api.routes.correlations import router as correlation_router
from spur.api.routes.deployments import router as deployment_router
from spur.api.routes.faults import manager as pool_pressure_manager
from spur.api.routes.faults import router as fault_router
from spur.api.routes.health import router as health_router
from spur.api.routes.incidents import router as incident_router
from spur.api.routes.investigations import router as investigation_router
from spur.core.config import get_settings
from spur.core.exceptions import register_exception_handlers
from spur.core.logging import configure_logging
from spur.core.telemetry import configure_telemetry, shutdown_telemetry
from spur.database.connection import engine

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging(settings.log_level)
    configure_telemetry(settings)
    logging.getLogger(__name__).info("Spur API starting", extra={"service": settings.service_name})
    yield
    await pool_pressure_manager.deactivate()
    shutdown_telemetry()
    await engine.dispose()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(health_router)
app.include_router(incident_router)
app.include_router(investigation_router)
app.include_router(correlation_router)
if settings.fault_injection_enabled and settings.environment.lower() in {"development", "test"}:
    app.include_router(deployment_router)
    app.include_router(fault_router)
register_exception_handlers(app)
FastAPIInstrumentor.instrument_app(app)
