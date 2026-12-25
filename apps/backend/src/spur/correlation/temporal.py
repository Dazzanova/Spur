from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import timedelta
from typing import Any

from spur.correlation.scoring import CorrelationScorer, ScoredRelationship
from spur.telemetry.schemas import NormalizedEvent


def _compatible_environment(left: NormalizedEvent, right: NormalizedEvent) -> bool:
    return not (left.environment and right.environment and left.environment != right.environment)


def _meaningful_pair(anomaly: NormalizedEvent, observation: NormalizedEvent) -> bool:
    if observation.event_type == "metric_anomaly":
        return anomaly.service_name == observation.service_name and anomaly.attributes.get(
            "metric.name"
        ) != observation.attributes.get("metric.name")
    if observation.event_type == "log":
        return str(observation.severity or "").upper() in {"WARN", "WARNING", "ERROR", "CRITICAL"}
    if observation.event_type != "trace_span":
        return False

    attributes: dict[str, Any] = observation.attributes
    try:
        status = int(
            attributes.get("http.response.status_code", attributes.get("http.status_code", 0))
        )
    except (TypeError, ValueError):
        status = 0
    if status >= 500:
        return True
    if anomaly.attributes.get("metric.name") != "latency_p95":
        return False
    try:
        duration = float(attributes.get("duration_ms", 0.0))
        current_seconds = float(anomaly.attributes.get("current_mean", 0.0))
    except (TypeError, ValueError):
        return False
    return duration >= max(250.0, current_seconds * 500.0)


def _support_priority(observation: NormalizedEvent) -> int:
    """Prefer direct failed/slow span evidence over nearby, less specific log evidence."""
    if observation.event_type == "trace_span":
        try:
            status = int(
                observation.attributes.get(
                    "http.response.status_code", observation.attributes.get("http.status_code", 0)
                )
            )
        except (TypeError, ValueError):
            status = 0
        return 0 if status >= 500 else 1
    if observation.event_type == "log":
        return 2 if str(observation.severity or "").upper() in {"ERROR", "CRITICAL"} else 3
    return 4


def _ordered_pair(
    left: NormalizedEvent, right: NormalizedEvent
) -> tuple[NormalizedEvent, NormalizedEvent]:
    return (
        (left, right)
        if (left.timestamp, left.event_id) <= (right.timestamp, right.event_id)
        else (right, left)
    )


def temporal_relationships(
    events: list[NormalizedEvent],
    window_seconds: int,
    scorer: CorrelationScorer,
    max_candidates_per_anomaly: int = 20,
) -> list[ScoredRelationship]:
    """Match anomalies to nearby, same-service symptoms using time-indexed evidence."""
    if window_seconds <= 0 or max_candidates_per_anomaly <= 0:
        return []
    by_service: dict[str, list[NormalizedEvent]] = defaultdict(list)
    for event in events:
        if event.service_name:
            by_service[event.service_name].append(event)
    for group in by_service.values():
        group.sort(key=lambda item: (item.timestamp, item.event_id))

    relationships: dict[str, ScoredRelationship] = {}
    window = float(window_seconds)
    for service, group in by_service.items():
        timestamps = [item.timestamp for item in group]
        anomalies = [item for item in group if item.event_type == "metric_anomaly"]
        for anomaly in anomalies:
            start = anomaly.timestamp - timedelta(seconds=window)
            end = anomaly.timestamp + timedelta(seconds=window)
            first = bisect_left(timestamps, start)
            last = bisect_right(timestamps, end)
            possible = [
                item
                for item in group[first:last]
                if item.event_id != anomaly.event_id
                and _compatible_environment(anomaly, item)
                and _meaningful_pair(anomaly, item)
                and not (anomaly.trace_id and anomaly.trace_id == item.trace_id)
            ]
            possible.sort(
                key=lambda item: (
                    _support_priority(item),
                    abs((item.timestamp - anomaly.timestamp).total_seconds()),
                    item.timestamp,
                    item.event_id,
                )
            )
            for observation in possible[:max_candidates_per_anomaly]:
                source, target = _ordered_pair(anomaly, observation)
                delta = abs((target.timestamp - source.timestamp).total_seconds())
                temporal = scorer.temporal_component(delta, window)
                anomaly_score = max(
                    CorrelationScorer.anomaly_component(anomaly) or 0.0,
                    CorrelationScorer.anomaly_component(observation) or 0.0,
                )
                anomaly_pair = observation.event_type == "metric_anomaly"
                relationship_type = "anomaly_cooccurrence" if anomaly_pair else "temporal_relation"
                components = {
                    "temporal": temporal,
                    "anomaly": anomaly_score,
                    "relationship_context": CorrelationScorer.relationship_context_component(
                        relationship_type
                    ),
                    **CorrelationScorer.quality_components(source, target),
                }
                explanation = (
                    f"A {anomaly.attributes.get('metric.name', 'metric')} anomaly and "
                    f"{observation.event_type} evidence for {service} were observed "
                    f"{delta:.1f}s apart within the {window_seconds}s window."
                    " Service and event types match; timing does not establish causation."
                )
                relationship = ScoredRelationship(
                    source_event_id=source.event_id,
                    target_event_id=target.event_id,
                    relationship_type=relationship_type,
                    method="same_service_anomaly_symptom_window",
                    strength=scorer.score(components, relationship_type),
                    component_scores=components,
                    explanation=explanation,
                )
                relationships[relationship.relationship_key] = relationship

    return sorted(
        relationships.values(),
        key=lambda item: (-item.strength, item.relationship_type, item.relationship_key),
    )
