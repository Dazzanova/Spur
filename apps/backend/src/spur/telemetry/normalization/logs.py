from datetime import UTC, datetime
from typing import Any

from spur.telemetry.normalization.common import parse_json_object, stable_event_id, utc_from_unix_ns
from spur.telemetry.schemas import NormalizedEvent


def normalize_loki_entry(
    labels: dict[str, str],
    timestamp_ns: str | int,
    line: str,
    query: str,
    start: datetime,
    end: datetime,
    structured_metadata: list[dict[str, Any]] | None = None,
) -> NormalizedEvent:
    payload = parse_json_object(line)
    attributes: dict[str, Any] = payload.copy() if payload else {"log.line": line}
    for item in structured_metadata or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            attributes[item["name"]] = item.get("value")

    def first_value(*names: str) -> Any:
        for name in names:
            if name in attributes:
                return attributes[name]
        return None

    message = first_value("message", "msg")
    message = str(message) if message is not None else line
    timestamp = utc_from_unix_ns(timestamp_ns)
    service = labels.get("service_name") or first_value("service.name", "service_name", "service")
    environment = (
        labels.get("deployment_environment")
        or first_value("deployment.environment", "environment")
        or labels.get("environment")
    )
    trace_id = first_value("trace_id", "traceID", "traceId", "otelTraceID") or labels.get(
        "trace_id"
    )
    span_id = first_value("span_id", "spanID", "spanId", "otelSpanID") or labels.get("span_id")
    severity = first_value("severity", "level", "severity_text") or labels.get("severity_text")
    if isinstance(severity, str):
        severity = severity.upper()

    return NormalizedEvent(
        event_id=stable_event_id("loki", "log", [timestamp.isoformat(), labels, line]),
        event_type="log",
        timestamp=timestamp,
        ingested_at=datetime.now(UTC),
        service_name=str(service) if service else None,
        environment=str(environment) if environment else None,
        severity=str(severity) if severity else None,
        trace_id=str(trace_id) if trace_id else None,
        span_id=str(span_id) if span_id else None,
        source="loki",
        message=message,
        resource_attributes={key: value for key, value in labels.items()},
        attributes=attributes,
        source_reference={
            "backend": "loki",
            "query": query,
            "time_range": {"start": start.isoformat(), "end": end.isoformat()},
            "labels": labels,
        },
    )
