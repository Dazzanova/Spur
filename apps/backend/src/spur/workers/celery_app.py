import asyncio
import uuid

from celery import Celery
from opentelemetry import metrics
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource

from spur.core.config import get_settings

settings = get_settings()
celery_app = Celery("spur", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
)

_worker_meter_provider: MeterProvider | None = None


def configure_worker_metrics() -> None:
    global _worker_meter_provider
    if _worker_meter_provider is not None:
        return
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=settings.otel_exporter_otlp_endpoint, insecure=True),
        export_interval_millis=5_000,
    )
    _worker_meter_provider = MeterProvider(
        resource=Resource.create(
            {
                "service.name": "spur-correlation-worker",
                "deployment.environment": settings.environment,
            }
        ),
        metric_readers=[reader],
    )
    metrics.set_meter_provider(_worker_meter_provider)


def flush_worker_metrics() -> None:
    if _worker_meter_provider is not None:
        _worker_meter_provider.force_flush(timeout_millis=1_500)


@celery_app.task(name="spur.workers.healthcheck.ping")
def ping() -> str:
    return "pong"


@celery_app.task(name="spur.correlation.execute")
def run_correlation_task(run_id: str) -> dict[str, object]:
    configure_worker_metrics()
    from spur.correlation.service import dispose_worker_engine, execute_correlation

    async def run() -> dict[str, object]:
        try:
            return await execute_correlation(uuid.UUID(run_id))
        finally:
            await dispose_worker_engine()
            flush_worker_metrics()

    return asyncio.run(run())
