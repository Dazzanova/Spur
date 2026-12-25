from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict, deque
from datetime import timedelta
from typing import Any

from spur.correlation.scoring import CorrelationScorer, ScoredRelationship
from spur.telemetry.schemas import NormalizedEvent


def _service_callers(events: list[NormalizedEvent]) -> dict[str, set[str]]:
    by_trace_span = {
        (event.trace_id, event.span_id): event
        for event in events
        if event.event_type == "trace_span" and event.trace_id and event.span_id
    }
    callers: dict[str, set[str]] = defaultdict(set)
    for child in events:
        if child.event_type != "trace_span" or not child.trace_id or not child.parent_span_id:
            continue
        parent = by_trace_span.get((child.trace_id, child.parent_span_id))
        if (
            parent is not None
            and parent.service_name
            and child.service_name
            and parent.service_name != child.service_name
        ):
            callers[child.service_name].add(parent.service_name)
    return callers


def _is_operational_signal(event: NormalizedEvent) -> bool:
    if event.event_type == "metric_anomaly":
        return True
    if event.event_type == "log":
        return str(event.severity or "").upper() in {"WARN", "WARNING", "ERROR", "CRITICAL"}
    if event.event_type == "trace_span":
        attributes: dict[str, Any] = event.attributes
        try:
            status = int(
                attributes.get("http.response.status_code", attributes.get("http.status_code", 0))
            )
        except (TypeError, ValueError):
            status = 0
        return status >= 500
    return False


def _affected_services(service: str, callers: dict[str, set[str]]) -> set[str]:
    affected = {service}
    pending = deque([service])
    while pending:
        dependency = pending.popleft()
        for caller in sorted(callers.get(dependency, set())):
            if caller not in affected:
                affected.add(caller)
                pending.append(caller)
    return affected


def deployment_relationships(
    events: list[NormalizedEvent],
    window_minutes: int,
    scorer: CorrelationScorer,
    max_candidates: int = 2_000,
) -> list[ScoredRelationship]:
    """Associate a deployment with relevant service evidence and trace-derived callers."""
    if window_minutes <= 0 or max_candidates <= 0:
        return []
    deployments = sorted(
        (event for event in events if event.event_type == "deployment" and event.service_name),
        key=lambda event: (event.timestamp, event.event_id),
    )
    callers = _service_callers(events)
    by_service: dict[str, list[NormalizedEvent]] = defaultdict(list)
    for event in events:
        if event.service_name and event.event_type != "deployment":
            by_service[event.service_name].append(event)
    for group in by_service.values():
        group.sort(key=lambda item: (item.timestamp, item.event_id))

    relationships: dict[str, ScoredRelationship] = {}
    window_seconds = float(window_minutes * 60)
    for deployment in deployments:
        service_name = deployment.service_name
        if service_name is None:
            continue
        start = deployment.timestamp
        end = start + timedelta(seconds=window_seconds)
        deployed_trace_ids = {
            span.trace_id
            for span in by_service.get(service_name, [])
            if span.event_type == "trace_span" and span.trace_id
        }
        candidates: list[tuple[tuple[int, float, str], NormalizedEvent, bool]] = []
        for related_service in sorted(_affected_services(service_name, callers)):
            group = by_service.get(related_service, [])
            timestamps = [item.timestamp for item in group]
            first = bisect_left(timestamps, start)
            last = bisect_right(timestamps, end)
            for observation in group[first:last]:
                if (
                    observation.environment
                    and deployment.environment
                    and observation.environment != deployment.environment
                ):
                    continue
                if not _is_operational_signal(observation):
                    continue
                is_dependent_caller = related_service != service_name
                if is_dependent_caller and observation.event_type == "trace_span":
                    # Cross-service spans must share a trace with the deployed service.
                    if observation.trace_id not in deployed_trace_ids:
                        continue
                version = observation.attributes.get(
                    "deployment.version", observation.resource_attributes.get("service.version")
                )
                if version and str(version) not in {
                    str(deployment.attributes.get("deployment.new_version", ""))
                }:
                    continue
                elapsed = (observation.timestamp - deployment.timestamp).total_seconds()
                priority = {
                    "metric_anomaly": 0,
                    "trace_span": 1,
                    "log": 2,
                }.get(observation.event_type, 3)
                candidates.append(
                    ((priority, elapsed, observation.event_id), observation, is_dependent_caller)
                )

        for _, observation, is_dependent_caller in sorted(candidates)[:max_candidates]:
            elapsed = (observation.timestamp - deployment.timestamp).total_seconds()
            proximity = scorer.temporal_component(elapsed, window_seconds)
            components = {
                "deployment": proximity,
                "temporal": proximity,
                "anomaly": CorrelationScorer.anomaly_component(observation) or 0.0,
                "relationship_context": CorrelationScorer.relationship_context_component(
                    "deployment_association"
                ),
                **({"dependency": 1.0} if is_dependent_caller else {}),
                **CorrelationScorer.quality_components(deployment, observation),
            }
            relation = ScoredRelationship(
                source_event_id=deployment.event_id,
                target_event_id=observation.event_id,
                relationship_type="deployment_association",
                method=(
                    "post_deployment_trace_dependent_service"
                    if is_dependent_caller
                    else "same_service_post_deployment_window"
                ),
                strength=scorer.score(components, "deployment_association"),
                component_scores=components,
                explanation=(
                    f"The {observation.service_name} operational evidence occurred {elapsed:.1f}s "
                    f"after deployment of {service_name}."
                    + (
                        " The service is an observed trace caller of the deployed service."
                        if is_dependent_caller
                        else " The evidence is from the deployed service."
                    )
                    + " This is temporal association, not proof of causation."
                ),
            )
            relationships[relation.relationship_key] = relation
            if len(relationships) >= max_candidates:
                break

    return sorted(
        relationships.values(),
        key=lambda item: (-item.strength, item.relationship_type, item.relationship_key),
    )
