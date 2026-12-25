from base64 import b64decode
from datetime import UTC, datetime
from typing import Any

from spur.telemetry.normalization.common import stable_event_id, utc_from_unix_ns
from spur.telemetry.schemas import NormalizedEvent, TraceSpan


def decode_otel_id(value: str | None) -> str | None:
    if not value:
        return None
    if all(char in "0123456789abcdefABCDEF" for char in value) and len(value) in (16, 32):
        return value.lower()
    try:
        padded = value + ("=" * (-len(value) % 4))
        decoded = b64decode(padded, validate=True)
        return decoded.hex() if decoded else value
    except (ValueError, TypeError):
        return value


def decode_any_value(value: dict[str, Any]) -> Any:
    for key in (
        "stringValue",
        "boolValue",
        "intValue",
        "doubleValue",
        "bytesValue",
    ):
        if key in value:
            return value[key]
    if "arrayValue" in value:
        return [
            decode_any_value(item.get("value", {}))
            for item in value["arrayValue"].get("values", [])
        ]
    if "kvlistValue" in value:
        return {
            item["key"]: decode_any_value(item.get("value", {}))
            for item in value["kvlistValue"].get("values", [])
            if isinstance(item, dict) and isinstance(item.get("key"), str)
        }
    return value


def decode_attributes(items: list[dict[str, Any]] | None) -> dict[str, Any]:
    return {
        item["key"]: decode_any_value(item.get("value", {}))
        for item in items or []
        if isinstance(item, dict) and isinstance(item.get("key"), str)
    }


def _span_batches(response: dict[str, Any]) -> list[dict[str, Any]]:
    batches = response.get("batches")
    if isinstance(batches, list):
        return [item for item in batches if isinstance(item, dict)]
    resource_spans = response.get("resourceSpans")
    if not isinstance(resource_spans, list):
        return []
    flattened: list[dict[str, Any]] = []
    for resource_span in resource_spans:
        if not isinstance(resource_span, dict):
            continue
        resource = resource_span.get("resource", {})
        scope_spans = resource_span.get(
            "scopeSpans", resource_span.get("instrumentationLibrarySpans", [])
        )
        if isinstance(scope_spans, list):
            flattened.extend(
                {"resource": resource, "scopeSpans": [scope_span]}
                for scope_span in scope_spans
                if isinstance(scope_span, dict)
            )
    return flattened


def normalize_tempo_trace(
    response: dict[str, Any], trace_id: str, start: datetime, end: datetime
) -> list[TraceSpan]:
    spans: list[TraceSpan] = []
    for batch in _span_batches(response):
        raw_resource = batch.get("resource", {})
        resource = (
            decode_attributes(raw_resource.get("attributes"))
            if isinstance(raw_resource, dict)
            else {}
        )
        service = resource.get("service.name")
        environment = resource.get("deployment.environment")
        scope_spans = batch.get("scopeSpans", batch.get("instrumentationLibrarySpans", []))
        if not isinstance(scope_spans, list):
            continue
        for scope_span in scope_spans:
            if not isinstance(scope_span, dict):
                continue
            raw_spans = scope_span.get("spans", [])
            if not isinstance(raw_spans, list):
                continue
            for raw in raw_spans:
                if not isinstance(raw, dict):
                    continue
                attributes = decode_attributes(raw.get("attributes"))
                started_at = utc_from_unix_ns(raw.get("startTimeUnixNano", "0"))
                ended_at = utc_from_unix_ns(raw.get("endTimeUnixNano", "0"))
                raw_status = raw.get("status", {})
                status = (
                    raw_status.get("code", "unset") if isinstance(raw_status, dict) else "unset"
                )
                http_status = attributes.get(
                    "http.response.status_code", attributes.get("http.status_code")
                )
                try:
                    http_status_code = int(http_status) if http_status is not None else None
                except (TypeError, ValueError):
                    http_status_code = None
                spans.append(
                    TraceSpan(
                        trace_id=decode_otel_id(raw.get("traceId")) or trace_id,
                        span_id=decode_otel_id(raw.get("spanId")) or "",
                        parent_span_id=decode_otel_id(raw.get("parentSpanId")),
                        service_name=str(service) if service else None,
                        environment=str(environment) if environment else None,
                        name=str(raw.get("name", "unknown")),
                        kind=str(raw.get("kind")) if raw.get("kind") is not None else None,
                        started_at=started_at,
                        ended_at=ended_at,
                        duration_ms=max(0.0, (ended_at - started_at).total_seconds() * 1_000),
                        status=str(status),
                        http_status_code=http_status_code,
                        resource_attributes=resource,
                        attributes=attributes,
                        source_reference={
                            "backend": "tempo",
                            "trace_id": trace_id,
                            "query": f"GET /api/traces/{trace_id}",
                            "time_range": {"start": start.isoformat(), "end": end.isoformat()},
                        },
                    )
                )
    return spans


def span_event_id(span: TraceSpan) -> str:
    return stable_event_id(
        "tempo", "trace_span", [span.trace_id, span.span_id, span.started_at.isoformat()]
    )


def span_to_event(span: TraceSpan) -> NormalizedEvent:
    attributes = span.attributes.copy()
    attributes.update(
        {
            "span.name": span.name,
            "span.kind": span.kind,
            "duration_ms": span.duration_ms,
            "otel.status_code": span.status,
        }
    )
    if span.http_status_code is not None:
        attributes["http.response.status_code"] = span.http_status_code
    return NormalizedEvent(
        event_id=span_event_id(span),
        event_type="trace_span",
        timestamp=span.started_at,
        ingested_at=datetime.now(UTC),
        service_name=span.service_name,
        environment=span.environment,
        trace_id=span.trace_id,
        span_id=span.span_id,
        parent_span_id=span.parent_span_id,
        source="tempo",
        severity="ERROR"
        if str(span.status).upper() in {"2", "ERROR", "STATUS_CODE_ERROR"}
        else None,
        message=f"{span.name} completed in {span.duration_ms:.2f} ms",
        resource_attributes=span.resource_attributes,
        attributes=attributes,
        source_reference=span.source_reference,
    )
