from __future__ import annotations

from collections import defaultdict

from spur.correlation.scoring import CorrelationScorer, ScoredRelationship
from spur.telemetry.schemas import NormalizedEvent


def trace_relationships(
    events: list[NormalizedEvent], scorer: CorrelationScorer
) -> list[ScoredRelationship]:
    """Create direct span edges and at most one trace anchor for each trace-correlated log."""
    spans = sorted(
        (event for event in events if event.event_type == "trace_span" and event.trace_id),
        key=lambda event: (event.trace_id or "", event.span_id or "", event.event_id),
    )
    by_trace: dict[str, list[NormalizedEvent]] = defaultdict(list)
    by_span: dict[tuple[str, str], NormalizedEvent] = {}
    for span in spans:
        trace_id = span.trace_id or ""
        by_trace[trace_id].append(span)
        if span.span_id:
            key = (trace_id, span.span_id)
            current = by_span.get(key)
            if current is None or span.event_id < current.event_id:
                by_span[key] = span

    relationships: dict[str, ScoredRelationship] = {}
    for child in spans:
        if not child.parent_span_id or not child.trace_id:
            continue
        parent = by_span.get((child.trace_id, child.parent_span_id))
        if parent is None or parent.event_id == child.event_id:
            continue
        quality = CorrelationScorer.quality_components(parent, child)
        operational_impact = max(
            CorrelationScorer.anomaly_component(parent) or 0.0,
            CorrelationScorer.anomaly_component(child) or 0.0,
        )
        child_edge = ScoredRelationship(
            source_event_id=parent.event_id,
            target_event_id=child.event_id,
            relationship_type="parent_child_span",
            method="parent_span_id",
            strength=scorer.score(
                {
                    "trace": 1.0,
                    "anomaly": operational_impact,
                    "relationship_context": CorrelationScorer.relationship_context_component(
                        "parent_child_span"
                    ),
                    **quality,
                },
                "parent_child_span",
            ),
            component_scores={
                "trace": 1.0,
                "anomaly": operational_impact,
                "relationship_context": CorrelationScorer.relationship_context_component(
                    "parent_child_span"
                ),
                **quality,
            },
            explanation=(
                "The target span directly names the source span as its parent in the same trace."
            ),
        )
        relationships[child_edge.relationship_key] = child_edge
        if parent.service_name and child.service_name and parent.service_name != child.service_name:
            components = {
                "trace": 1.0,
                "dependency": 1.0,
                "anomaly": operational_impact,
                "relationship_context": CorrelationScorer.relationship_context_component(
                    "service_dependency"
                ),
                **quality,
            }
            dependency = ScoredRelationship(
                source_event_id=parent.event_id,
                target_event_id=child.event_id,
                relationship_type="service_dependency",
                method="trace_parent_child",
                strength=scorer.score(components, "service_dependency"),
                component_scores=components,
                explanation=(
                    f"A {parent.service_name} span is the direct parent of a "
                    f"{child.service_name} span. This dependency is established by trace IDs "
                    "and parent-span data, not timing alone."
                ),
            )
            relationships[dependency.relationship_key] = dependency

    for log in sorted(
        (event for event in events if event.event_type == "log" and event.trace_id),
        key=lambda event: (event.trace_id or "", event.span_id or "", event.event_id),
    ):
        trace_id = log.trace_id or ""
        trace_spans = by_trace.get(trace_id, [])
        if not trace_spans:
            continue
        anchor = by_span.get((trace_id, log.span_id)) if log.span_id else None
        method = "trace_and_span_id"
        trace_strength = 1.0
        if anchor is None:
            roots = [span for span in trace_spans if not span.parent_span_id]
            anchor = roots[0] if roots else trace_spans[0]
            method = "shared_trace_id_anchor"
            trace_strength = 0.75
        if anchor.event_id == log.event_id:
            continue
        components = {
            "trace": trace_strength,
            "anomaly": max(
                CorrelationScorer.anomaly_component(log) or 0.0,
                CorrelationScorer.anomaly_component(anchor) or 0.0,
            ),
            "relationship_context": CorrelationScorer.relationship_context_component(
                "same_trace"
            ),
            **CorrelationScorer.quality_components(log, anchor),
        }
        relation = ScoredRelationship(
            source_event_id=log.event_id,
            target_event_id=anchor.event_id,
            relationship_type="same_trace",
            method=method,
            strength=scorer.score(components, "same_trace"),
            component_scores=components,
            explanation=(
                "The log and trace span share an exact span ID."
                if method == "trace_and_span_id"
                else (
                    "The log and trace span share a trace ID; "
                    "the selected span is the trace anchor."
                )
            ),
        )
        relationships[relation.relationship_key] = relation

    return sorted(
        relationships.values(),
        key=lambda item: (-item.strength, item.relationship_type, item.relationship_key),
    )
