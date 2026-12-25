import hashlib
import json
from typing import Any

from spur.models.evidence import EvidenceItem
from spur.telemetry.schemas import NormalizedEvent


def fingerprint_event(event: NormalizedEvent) -> str:
    return hashlib.sha256(event.event_id.encode()).hexdigest()


def evidence_row(incident_id: Any, event: NormalizedEvent) -> EvidenceItem:
    return EvidenceItem(
        incident_id=incident_id,
        fingerprint=fingerprint_event(event),
        event_id=event.event_id,
        event_type=event.event_type,
        source=event.source,
        timestamp=event.timestamp,
        ingested_at=event.ingested_at,
        service_name=event.service_name,
        environment=event.environment,
        severity=event.severity,
        trace_id=event.trace_id,
        span_id=event.span_id,
        parent_span_id=event.parent_span_id,
        classification=event.classification,
        message=event.message,
        resource_attributes=event.resource_attributes,
        attributes=event.attributes,
        source_reference=event.source_reference,
    )


def timeline_summary(event: NormalizedEvent) -> str:
    if event.message:
        return event.message[:1_000]
    if event.event_type == "metric_anomaly":
        return str(event.attributes.get("metric.name", "Metric anomaly"))
    return f"{event.event_type} from {event.service_name or event.source}"


def json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))
