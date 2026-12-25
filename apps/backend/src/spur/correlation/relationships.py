from spur.correlation.deployment import deployment_relationships
from spur.correlation.graph import GraphSelection, select_relationships
from spur.correlation.scoring import CorrelationScorer, ScoredRelationship
from spur.correlation.temporal import temporal_relationships
from spur.correlation.trace_graph import trace_relationships
from spur.telemetry.schemas import NormalizedEvent


def generate_relationship_candidates(
    events: list[NormalizedEvent],
    temporal_window_seconds: int,
    deployment_window_minutes: int,
    scorer: CorrelationScorer,
    *,
    max_candidates: int,
    temporal_candidates_per_anomaly: int,
) -> list[ScoredRelationship]:
    """Generate evidence-only candidates before deduplication and capacity pruning."""
    return [
        *trace_relationships(events, scorer),
        *temporal_relationships(
            events, temporal_window_seconds, scorer, temporal_candidates_per_anomaly
        ),
        *deployment_relationships(
            events, deployment_window_minutes, scorer, max_candidates=max_candidates
        ),
    ]


def rank_evidence_graph(
    events: list[NormalizedEvent],
    temporal_window_seconds: int,
    deployment_window_minutes: int,
    scorer: CorrelationScorer,
    *,
    min_score: float,
    max_relationships: int,
    max_per_source: int,
    max_per_type: int,
    max_candidates: int,
    temporal_candidates_per_anomaly: int,
) -> GraphSelection:
    candidates = generate_relationship_candidates(
        events,
        temporal_window_seconds,
        deployment_window_minutes,
        scorer,
        max_candidates=max_candidates,
        temporal_candidates_per_anomaly=temporal_candidates_per_anomaly,
    )
    return select_relationships(
        candidates,
        min_score=min_score,
        max_relationships=max_relationships,
        max_per_source=max_per_source,
        max_per_type=max_per_type,
        max_candidates=max_candidates,
    )


def correlate_events(
    events: list[NormalizedEvent],
    temporal_window_seconds: int,
    deployment_window_minutes: int,
    scorer: CorrelationScorer | None = None,
) -> list[ScoredRelationship]:
    """Compatibility wrapper for callers that only need the ranked relationship list."""
    selection = rank_evidence_graph(
        events,
        temporal_window_seconds,
        deployment_window_minutes,
        scorer or CorrelationScorer(),
        min_score=0.0,
        max_relationships=10_000,
        max_per_source=500,
        max_per_type=10_000,
        max_candidates=100_000,
        temporal_candidates_per_anomaly=20,
    )
    return selection.relationships
