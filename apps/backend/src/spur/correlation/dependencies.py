import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from spur.telemetry.schemas import NormalizedEvent


@dataclass(frozen=True)
class DependencyObservation:
    source_service: str
    target_service: str
    trace_id: str
    source_event_id: str
    target_event_id: str
    occurred_at: datetime
    request_failed: bool
    duration_ms: float


def dependencies_from_events(events: list[NormalizedEvent]) -> list[DependencyObservation]:
    spans = [event for event in events if event.event_type == "trace_span" and event.trace_id]
    by_span = {(event.trace_id or "", event.span_id): event for event in spans if event.span_id}
    edges: list[DependencyObservation] = []
    for child in spans:
        if not child.parent_span_id or not child.service_name or not child.trace_id:
            continue
        parent = by_span.get((child.trace_id, child.parent_span_id))
        if parent is None or not parent.service_name or parent.service_name == child.service_name:
            continue
        status = child.attributes.get(
            "http.response.status_code", child.attributes.get("http.status_code")
        )
        status_code_failed = isinstance(status, (int, float)) and status >= 500
        otel_status = str(child.attributes.get("otel.status_code", "")).upper()
        failed = status_code_failed or otel_status in {"2", "ERROR", "STATUS_CODE_ERROR"}
        try:
            duration = max(0.0, float(child.attributes.get("duration_ms", 0.0)))
        except (TypeError, ValueError):
            duration = 0.0
        edges.append(
            DependencyObservation(
                source_service=parent.service_name,
                target_service=child.service_name,
                trace_id=child.trace_id,
                source_event_id=parent.event_id,
                target_event_id=child.event_id,
                occurred_at=child.timestamp,
                request_failed=failed,
                duration_ms=duration,
            )
        )
    return edges


def aggregate_dependencies(
    edges: list[DependencyObservation],
) -> list[dict[str, object]]:
    groups: dict[tuple[str, str], list[DependencyObservation]] = defaultdict(list)
    for edge in edges:
        groups[(edge.source_service, edge.target_service)].append(edge)
    return [
        {
            "source_service": source,
            "target_service": target,
            "request_count": len(items),
            "failed_request_count": sum(edge.request_failed for edge in items),
            "mean_duration_ms": round(sum(edge.duration_ms for edge in items) / len(items), 2),
            "last_seen_at": max(edge.occurred_at for edge in items),
            "evidence_ids": sorted({edge.target_event_id for edge in items}),
        }
        for (source, target), items in sorted(groups.items())
    ]


class DependencyTopologyCache:
    def __init__(self, ttl_seconds: float = 30.0, max_entries: int = 128) -> None:
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._entries: dict[str, tuple[float, list[dict[str, object]]]] = {}

    def get(self, key: str) -> list[dict[str, object]] | None:
        item = self._entries.get(key)
        if item is None:
            return None
        expires_at, value = item
        if expires_at <= time.monotonic():
            del self._entries[key]
            return None
        return value

    def set(self, key: str, value: list[dict[str, object]]) -> None:
        if len(self._entries) >= self._max_entries:
            oldest = min(self._entries, key=lambda item: self._entries[item][0])
            del self._entries[oldest]
        self._entries[key] = (time.monotonic() + self._ttl_seconds, value)
