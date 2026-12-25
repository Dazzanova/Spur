import asyncio
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from spur.core.config import Settings
from spur.telemetry.collectors.common import (
    CollectorBatch,
    ConnectorError,
    request_json,
    service_job,
    timeout_client,
    validate_window,
)
from spur.telemetry.normalization.metrics import normalize_prometheus_range
from spur.telemetry.schemas import MetricSeries


class MetricQuery(StrEnum):
    REQUEST_RATE = "request_rate"
    LATENCY_P50 = "latency_p50"
    LATENCY_P95 = "latency_p95"
    LATENCY_P99 = "latency_p99"
    ERROR_RATE = "error_rate"
    DATABASE_POOL_UTILIZATION = "database_pool_utilization"
    SIMULATOR_DATABASE_POOL_UTILIZATION = "simulator_database_pool_utilization"


ALL_SERVICES = sorted(
    [
        "spur-api",
        "simulator-gateway",
        "simulator-checkout",
        "simulator-payment",
        "simulator-inventory",
    ]
)


class PrometheusConnector:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _promql(self, kind: MetricQuery, services: list[str] | None) -> str:
        selected = (
            sorted({service_job(service) for service in services}) if services else ALL_SERVICES
        )
        jobs = "|".join(selected)
        routes = "/checkout|/charge|/reserve|/health/ready"
        count = (
            f'http_server_request_duration_seconds_count{{job=~"{jobs}",http_route=~"{routes}"}}'
        )
        if kind == MetricQuery.REQUEST_RATE:
            return f"sum by (job, http_route) (rate({count}[1m]))"
        latency_quantiles = {
            MetricQuery.LATENCY_P50: "0.50",
            MetricQuery.LATENCY_P95: "0.95",
            MetricQuery.LATENCY_P99: "0.99",
        }
        if kind in latency_quantiles:
            quantile = latency_quantiles[kind]
            if selected == ["simulator-payment"]:
                # This application histogram measures payment authorization itself, rather
                # than the enclosing HTTP server span (which can have unrelated overhead).
                buckets = (
                    "spur_payment_request_duration_seconds_bucket"
                    '{job="simulator-payment"}'
                )
                return (
                    f"histogram_quantile({quantile}, "
                    f"sum by (le, job) "
                    f"(rate({buckets}[{self._settings.correlation_histogram_rate_seconds}s])))"
                )
            buckets = (
                "http_server_request_duration_seconds_bucket"
                f'{{job=~"{jobs}",http_route=~"{routes}"}}'
            )
            return (
                f"histogram_quantile({quantile}, "
                f"sum by (le, job, http_route) "
                f"(rate({buckets}[{self._settings.correlation_histogram_rate_seconds}s])))"
            )
        if kind == MetricQuery.ERROR_RATE:
            failed = (
                "http_server_request_duration_seconds_count"
                f'{{job=~"{jobs}",http_route=~"{routes}",http_response_status_code=~"5.."}}'
            )
            return (
                f"sum by (job, http_route) (rate({failed}[1m])) "
                f"/ clamp_min(sum by (job, http_route) (rate({count}[1m])), 0.000001) "
                f"or on (job, http_route) (0 * sum by (job, http_route) (rate({count}[1m])))"
            )
        if kind == MetricQuery.SIMULATOR_DATABASE_POOL_UTILIZATION:
            if "simulator-checkout" not in selected:
                return 'spur_simulator_database_pool_checked_out{job="simulator-checkout"} * 0'
            return (
                'spur_simulator_database_pool_checked_out{job="simulator-checkout"}'
                ' / clamp_min(spur_simulator_database_pool_capacity{job="simulator-checkout"}, 1)'
            )
        if "spur-api" not in selected:
            return 'spur_database_pool_checked_out{job="spur-api"} * 0'
        return (
            'spur_database_pool_checked_out{job="spur-api"}'
            ' / clamp_min(spur_database_pool_capacity{job="spur-api"}, 1)'
        )

    async def instant_query(
        self, kind: MetricQuery, service_name: str | None = None
    ) -> dict[str, Any]:
        services = [service_name] if service_name else None
        query = self._promql(kind, services)
        async with timeout_client(
            self._settings.prometheus_url,
            self._settings.telemetry_query_timeout_seconds,
        ) as client:
            return await request_json(client, "prometheus", "/api/v1/query", {"query": query})

    async def query_range(
        self,
        kind: MetricQuery,
        start: datetime,
        end: datetime,
        service_name: str | None = None,
    ) -> list[MetricSeries]:
        services = [service_name] if service_name else None
        return await self._query_range(kind, start, end, services)

    async def _query_range(
        self,
        kind: MetricQuery,
        start: datetime,
        end: datetime,
        services: list[str] | None,
    ) -> list[MetricSeries]:
        baseline_padding = timedelta(minutes=self._settings.correlation_baseline_minutes)
        validate_window(
            start,
            end,
            timedelta(hours=self._settings.correlation_max_range_hours) + baseline_padding,
        )
        query = self._promql(kind, services)
        step = max(
            self._settings.correlation_step_seconds,
            int((end - start).total_seconds() / 1000),
        )
        params: dict[str, str | float] = {
            "query": query,
            "start": start.timestamp(),
            "end": end.timestamp(),
            "step": f"{step}s",
        }
        async with timeout_client(
            self._settings.prometheus_url,
            self._settings.telemetry_query_timeout_seconds,
        ) as client:
            payload = await request_json(client, "prometheus", "/api/v1/query_range", params)
        unit = (
            "ratio"
            if kind in {
                MetricQuery.ERROR_RATE,
                MetricQuery.DATABASE_POOL_UTILIZATION,
                MetricQuery.SIMULATOR_DATABASE_POOL_UTILIZATION,
            }
            else "seconds"
            if kind in {MetricQuery.LATENCY_P50, MetricQuery.LATENCY_P95, MetricQuery.LATENCY_P99}
            else "requests/second"
        )
        return normalize_prometheus_range(kind.value, payload, query, start, end, unit=unit)

    async def collect(
        self,
        start: datetime,
        end: datetime,
        services: list[str] | None = None,
    ) -> CollectorBatch[MetricSeries]:
        selected = sorted(set(services)) if services else ALL_SERVICES
        if any(service not in ALL_SERVICES for service in selected):
            raise ValueError("unsupported service name")
        queries: list[tuple[MetricQuery, list[str]]] = []
        for kind in MetricQuery:
            if kind == MetricQuery.DATABASE_POOL_UTILIZATION:
                if "spur-api" in selected:
                    queries.append((kind, ["spur-api"]))
            elif kind == MetricQuery.SIMULATOR_DATABASE_POOL_UTILIZATION:
                if "simulator-checkout" in selected:
                    queries.append((kind, ["simulator-checkout"]))
            else:
                queries.append((kind, selected))

        async def collect_one(
            kind: MetricQuery, selected_services: list[str]
        ) -> tuple[list[MetricSeries], str | None]:
            try:
                return await self._query_range(kind, start, end, selected_services), None
            except (ConnectorError, ValueError) as exc:
                return [], str(exc)

        results = await asyncio.gather(
            *(collect_one(kind, services_for_query) for kind, services_for_query in queries)
        )
        records: list[MetricSeries] = []
        warnings: list[str] = []
        for query_records, warning in results:
            records.extend(query_records)
            if warning:
                warnings.append(warning)
        return CollectorBatch(records=records, warnings=warnings)
