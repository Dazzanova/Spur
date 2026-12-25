from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from spur.core.config import Settings
from spur.telemetry.collectors import loki as loki_module
from spur.telemetry.collectors import prometheus as prometheus_module
from spur.telemetry.collectors import tempo as tempo_module
from spur.telemetry.collectors.common import ConnectorError
from spur.telemetry.collectors.loki import LokiConnector
from spur.telemetry.collectors.prometheus import MetricQuery, PrometheusConnector
from spur.telemetry.collectors.tempo import TempoConnector
from spur.telemetry.normalization.logs import normalize_loki_entry
from spur.telemetry.normalization.traces import decode_otel_id, normalize_tempo_trace

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


def settings() -> Settings:
    return Settings(
        _env_file=None,
        prometheus_url="http://prometheus.test",
        loki_url="http://loki.test",
        tempo_url="http://tempo.test",
        telemetry_query_timeout_seconds=1,
    )


def _patch_client(monkeypatch: Any, module: Any, handler: Any) -> None:
    def factory(base_url: str, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout,
            transport=httpx.MockTransport(handler),
        )

    monkeypatch.setattr(module, "timeout_client", factory)


@pytest.mark.asyncio
async def test_prometheus_range_query_uses_fixed_template_and_normalizes(monkeypatch: Any) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "result": [
                        {
                            "metric": {"job": "simulator-payment", "http_route": "/charge"},
                            "values": [[NOW.timestamp(), "1.6"]],
                        }
                    ]
                },
            },
        )

    _patch_client(monkeypatch, prometheus_module, handler)
    series = await PrometheusConnector(settings()).query_range(
        MetricQuery.LATENCY_P95,
        NOW - timedelta(minutes=1),
        NOW,
        "simulator-payment",
    )

    assert len(series) == 1
    assert series[0].service_name == "simulator-payment"
    assert series[0].observations[0].value == 1.6
    assert 'job="simulator-payment"' in seen[0].url.params["query"]
    assert "spur_payment_request_duration_seconds_bucket" in seen[0].url.params["query"]
    assert "rate(" in seen[0].url.params["query"]
    assert "[120s]" in seen[0].url.params["query"]
    with pytest.raises(ValueError, match="unsupported service"):
        await PrometheusConnector(settings()).query_range(
            MetricQuery.REQUEST_RATE,
            NOW - timedelta(minutes=1),
            NOW,
            "unknown-service",
        )


@pytest.mark.asyncio
async def test_loki_connector_preserves_structured_metadata_and_source_reference(
    monkeypatch: Any,
) -> None:
    entry_time = str(int(NOW.timestamp() * 1_000_000_000))

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "result": [
                        {
                            "stream": {"service_name": "simulator-payment", "environment": "test"},
                            "values": [
                                [
                                    entry_time,
                                    '{"level":"error","message":"payment timeout"}',
                                    [{"name": "trace_id", "value": "a" * 32}],
                                ]
                            ],
                        }
                    ]
                },
            },
        )

    _patch_client(monkeypatch, loki_module, handler)
    events = await LokiConnector(settings()).query_logs(
        NOW - timedelta(minutes=1), NOW, service_name="simulator-payment"
    )

    assert len(events) == 1
    assert events[0].service_name == "simulator-payment"
    assert events[0].severity == "ERROR"
    assert events[0].trace_id == "a" * 32
    assert events[0].attributes["message"] == "payment timeout"
    assert events[0].source_reference["backend"] == "loki"


@pytest.mark.asyncio
async def test_tempo_connector_decodes_parent_child_spans(monkeypatch: Any) -> None:
    trace_id = "0123456789abcdef0123456789abcdef"
    span = {
        "traceId": trace_id,
        "spanId": "1111111111111111",
        "parentSpanId": "2222222222222222",
        "name": "POST /charge",
        "startTimeUnixNano": str(int(NOW.timestamp() * 1_000_000_000)),
        "endTimeUnixNano": str(int((NOW + timedelta(milliseconds=50)).timestamp() * 1_000_000_000)),
        "status": {"code": "2"},
        "attributes": [{"key": "http.response.status_code", "value": {"intValue": "503"}}],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith(trace_id)
        return httpx.Response(
            200,
            json={
                "batches": [
                    {
                        "resource": {
                            "attributes": [
                                {
                                    "key": "service.name",
                                    "value": {"stringValue": "simulator-payment"},
                                }
                            ]
                        },
                        "scopeSpans": [{"spans": [span]}],
                    }
                ]
            },
        )

    _patch_client(monkeypatch, tempo_module, handler)
    spans = await TempoConnector(settings()).get_trace(
        trace_id, NOW - timedelta(minutes=1), NOW + timedelta(minutes=1)
    )
    assert len(spans) == 1
    assert spans[0].trace_id == trace_id
    assert spans[0].parent_span_id == "2222222222222222"
    assert spans[0].service_name == "simulator-payment"
    assert spans[0].http_status_code == 503
    assert spans[0].duration_ms == pytest.approx(50)
    assert decode_otel_id("1111111111111111") == "1111111111111111"


@pytest.mark.parametrize(
    ("query_kind", "quantile"),
    [(MetricQuery.LATENCY_P50, "0.50"), (MetricQuery.LATENCY_P99, "0.99")],
)
def test_payment_latency_queries_use_histogram_percentiles(
    query_kind: MetricQuery, quantile: str
) -> None:
    query = PrometheusConnector(settings())._promql(query_kind, ["simulator-payment"])
    assert f"histogram_quantile({quantile}," in query
    assert "spur_payment_request_duration_seconds_bucket" in query


def test_loki_normalizer_reads_trace_context_and_severity_labels() -> None:
    event = normalize_loki_entry(
        {
            "service_name": "simulator-payment",
            "trace_id": "a" * 32,
            "span_id": "b" * 16,
            "severity_text": "ERROR",
        },
        str(int(NOW.timestamp() * 1_000_000_000)),
        "payment request failed",
        '{service_name="simulator-payment"}',
        NOW - timedelta(minutes=1),
        NOW,
    )
    assert event.trace_id == "a" * 32
    assert event.span_id == "b" * 16
    assert event.severity == "ERROR"


def test_tempo_normalizer_handles_incomplete_span_attributes() -> None:
    spans = normalize_tempo_trace(
        {"batches": [{"resource": {}, "scopeSpans": [{"spans": [{"name": "unknown"}]}]}]},
        "0" * 32,
        NOW - timedelta(minutes=1),
        NOW,
    )
    assert len(spans) == 1
    assert spans[0].service_name is None
    assert spans[0].duration_ms == 0


@pytest.mark.asyncio
async def test_tempo_caps_after_ranking_slow_and_recent_traces_across_services(
    monkeypatch: Any,
) -> None:
    slow_trace = "f" * 32
    duplicate_trace = "e" * 32
    recent_trace = "d" * 32
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/search":
            service = request.url.params["tags"].split("=", 1)[1]
            traces = (
                [
                    {"traceID": recent_trace, "durationMs": 50, "startTimeUnixNano": "400"},
                    {"traceID": duplicate_trace, "durationMs": 75, "startTimeUnixNano": "200"},
                ]
                if service == "simulator-checkout"
                else [
                    {"traceID": slow_trace, "durationMs": 1_600, "startTimeUnixNano": "300"},
                    {"traceID": duplicate_trace, "durationMs": 75, "startTimeUnixNano": "200"},
                ]
            )
            return httpx.Response(200, json={"traces": traces})
        trace_id = request.url.path.rsplit("/", 1)[-1]
        requested.append(trace_id)
        return httpx.Response(200, json={"batches": []})

    _patch_client(monkeypatch, tempo_module, handler)
    connector_settings = settings().model_copy(update={"correlation_max_traces": 2})
    batch = await TempoConnector(connector_settings).collect(
        NOW - timedelta(minutes=1),
        NOW,
        ["simulator-checkout", "simulator-payment"],
    )

    assert batch.records == []
    assert set(requested) == {slow_trace, duplicate_trace}
    assert recent_trace not in requested


@pytest.mark.asyncio
async def test_connectors_report_http_errors_as_connector_errors(monkeypatch: Any) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"status": "error", "error": "unavailable"})

    _patch_client(monkeypatch, prometheus_module, handler)
    with pytest.raises(ConnectorError, match="prometheus"):
        await PrometheusConnector(settings()).instant_query(MetricQuery.ERROR_RATE)
