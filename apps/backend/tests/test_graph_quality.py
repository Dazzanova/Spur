from datetime import UTC, datetime, timedelta

from spur.correlation.deployment import deployment_relationships
from spur.correlation.graph import select_relationships
from spur.correlation.scoring import CorrelationScorer, ScoredRelationship
from spur.correlation.temporal import temporal_relationships
from spur.correlation.trace_graph import trace_relationships
from spur.telemetry.schemas import NormalizedEvent

BASE = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


def event(
    event_id: str,
    seconds: int,
    event_type: str,
    service: str,
    *,
    source: str | None = None,
    **values: object,
) -> NormalizedEvent:
    event_source = (
        source
        or {
            "trace_span": "tempo",
            "log": "loki",
            "metric_anomaly": "prometheus",
            "deployment": "deployment_store",
        }[event_type]
    )
    return NormalizedEvent(
        event_id=event_id,
        event_type=event_type,
        timestamp=BASE + timedelta(seconds=seconds),
        ingested_at=BASE + timedelta(seconds=seconds + 1),
        service_name=service,
        environment="test",
        source=event_source,
        **values,
    )


def relation(
    source: str,
    target: str,
    kind: str,
    strength: float,
    method: str = "unit_test",
) -> ScoredRelationship:
    return ScoredRelationship(
        source_event_id=source,
        target_event_id=target,
        relationship_type=kind,
        method=method,
        strength=strength,
        component_scores={"trace": strength},
        explanation=f"Evidence supports {kind}.",
    )


def test_temporal_candidates_exclude_unrelated_services_and_normal_traffic() -> None:
    anomaly = event(
        "payment-anomaly",
        10,
        "metric_anomaly",
        "simulator-payment",
        attributes={"metric.name": "error_rate", "relative_change": 0.8},
        classification="calculated",
    )
    matching_error = event(
        "payment-error",
        12,
        "log",
        "simulator-payment",
        severity="ERROR",
    )
    unrelated_inventory_error = event(
        "inventory-error",
        11,
        "log",
        "simulator-inventory",
        severity="ERROR",
    )
    normal_payment_span = event(
        "normal-payment-span",
        13,
        "trace_span",
        "simulator-payment",
        trace_id="trace-a",
        span_id="span-a",
        attributes={"http.response.status_code": 200, "duration_ms": 20},
    )
    results = temporal_relationships(
        [anomaly, matching_error, unrelated_inventory_error, normal_payment_span],
        30,
        CorrelationScorer(),
        max_candidates_per_anomaly=5,
    )
    assert [(item.source_event_id, item.target_event_id) for item in results] == [
        ("payment-anomaly", "payment-error")
    ]


def test_temporal_candidates_are_bounded_per_anomaly_and_respect_window_boundary() -> None:
    anomaly = event(
        "anomaly",
        0,
        "metric_anomaly",
        "payment",
        attributes={"metric.name": "error_rate", "relative_change": 0.8},
        classification="calculated",
    )
    logs = [
        event(f"log-{index}", index, "log", "payment", severity="ERROR") for index in range(1, 8)
    ]
    results = temporal_relationships([anomaly, *logs], 7, CorrelationScorer(), 2)
    assert len(results) == 2
    assert all(item.strength >= 0 for item in results)


def test_trace_relationships_are_parent_child_and_do_not_expand_root_to_every_descendant() -> None:
    root = event("root", 0, "trace_span", "gateway", trace_id="trace", span_id="root")
    child = event(
        "child",
        1,
        "trace_span",
        "checkout",
        trace_id="trace",
        span_id="child",
        parent_span_id="root",
    )
    leaf = event(
        "leaf", 2, "trace_span", "payment", trace_id="trace", span_id="leaf", parent_span_id="child"
    )
    duplicate_leaf = leaf.model_copy(update={"ingested_at": BASE + timedelta(days=1)})
    results = trace_relationships([root, child, leaf, duplicate_leaf], CorrelationScorer())
    assert len(results) == 4
    assert sum(item.relationship_type == "service_dependency" for item in results) == 2
    assert {
        item.target_event_id for item in results if item.relationship_type == "parent_child_span"
    } == {
        "child",
        "leaf",
    }
    assert not any(
        item.source_event_id == "root" and item.target_event_id == "leaf" for item in results
    )


def test_trace_log_link_uses_exact_span_or_one_trace_anchor() -> None:
    root = event("root", 0, "trace_span", "gateway", trace_id="trace", span_id="root")
    child = event(
        "child",
        1,
        "trace_span",
        "payment",
        trace_id="trace",
        span_id="child",
        parent_span_id="root",
    )
    log = event("log", 2, "log", "payment", trace_id="trace", span_id="child")
    results = trace_relationships([root, child, log], CorrelationScorer())
    log_edges = [item for item in results if item.source_event_id == "log"]
    assert len(log_edges) == 1
    assert log_edges[0].target_event_id == "child"
    assert log_edges[0].method == "trace_and_span_id"


def test_deployment_edges_require_same_service_or_trace_derived_caller() -> None:
    deployment = event(
        "deploy",
        0,
        "deployment",
        "payment",
        attributes={"deployment.new_version": "2.0"},
    )
    checkout = event(
        "checkout-root",
        1,
        "trace_span",
        "checkout",
        trace_id="trace-a",
        span_id="checkout-span",
        attributes={"http.response.status_code": 502},
    )
    payment = event(
        "payment-failure",
        2,
        "trace_span",
        "payment",
        trace_id="trace-a",
        span_id="payment-span",
        parent_span_id="checkout-span",
        attributes={"http.response.status_code": 503},
    )
    unrelated = event(
        "inventory-deploy-window",
        3,
        "metric_anomaly",
        "inventory",
        attributes={"metric.name": "error_rate"},
        classification="calculated",
    )
    relationships = deployment_relationships(
        [deployment, checkout, payment, unrelated], 30, CorrelationScorer()
    )
    assert {(item.source_event_id, item.target_event_id) for item in relationships} == {
        ("deploy", "payment-failure"),
        ("deploy", "checkout-root"),
    }
    assert all("not proof of causation" in item.explanation for item in relationships)


def test_selection_deduplicates_stably_and_preserves_relationship_type_diversity() -> None:
    temporal = relation("anomaly", "log", "temporal_relation", 0.99)
    duplicate = relation("anomaly", "log", "temporal_relation", 0.8, "alternate_method")
    dependency = relation("checkout", "payment", "service_dependency", 0.9)
    selected = select_relationships(
        [temporal, duplicate, dependency],
        min_score=0.5,
        max_relationships=2,
        max_per_source=10,
        max_per_type=10,
        max_candidates=10,
    )
    again = select_relationships(
        [dependency, duplicate, temporal],
        min_score=0.5,
        max_relationships=2,
        max_per_source=10,
        max_per_type=10,
        max_candidates=10,
    )
    assert [item.relationship_key for item in selected.relationships] == [
        item.relationship_key for item in again.relationships
    ]
    assert {item.relationship_type for item in selected.relationships} == {
        "temporal_relation",
        "service_dependency",
    }
    assert selected.metadata["total_candidates"] == 3
    assert selected.metadata["unique_candidates"] == 2
    assert selected.metadata["deduplicated_candidates"] == 1
    assert selected.metadata["capacity_removed"] == 0


def test_equal_score_ties_prioritize_cross_service_evidence_over_internal_spans() -> None:
    candidates = [
        relation("service-child", "service-parent", "parent_child_span", 1.0),
        relation("checkout", "payment", "service_dependency", 1.0),
        relation("deployment", "payment-anomaly", "deployment_association", 1.0),
    ]
    selected = select_relationships(
        candidates,
        min_score=0.0,
        max_relationships=3,
        max_per_source=10,
        max_per_type=10,
        max_candidates=10,
    )
    assert [item.relationship_type for item in selected.relationships] == [
        "service_dependency",
        "deployment_association",
        "parent_child_span",
    ]


def test_selection_reports_threshold_capacity_and_candidate_truncation() -> None:
    candidates = [
        relation("a", "b", "temporal_relation", 0.9),
        relation("a", "c", "temporal_relation", 0.8),
        relation("d", "e", "service_dependency", 0.2),
    ]
    selection = select_relationships(
        candidates,
        min_score=0.5,
        max_relationships=1,
        max_per_source=1,
        max_per_type=5,
        max_candidates=2,
    )
    assert len(selection.relationships) == 1
    assert selection.metadata["threshold_removed"] == 0
    assert selection.metadata["capacity_removed"] == 1
    assert selection.metadata["candidate_generation_truncated"] is True
    assert selection.metadata["truncated"] is True


def test_scoring_penalizes_unobserved_applicable_features_and_keys_preserve_direction() -> None:
    scorer = CorrelationScorer()
    partial = scorer.score({"temporal": 1.0}, "temporal_relation")
    complete = scorer.score(
        {
            "temporal": 1.0,
            "anomaly": 1.0,
            "evidence_quality": 1.0,
            "source_reliability": 1.0,
            "relationship_context": 1.0,
        },
        "temporal_relation",
    )
    assert partial < complete
    assert complete == 1.0
    assert (
        relation("a", "b", "service_dependency", 0.8).relationship_key
        != relation("b", "a", "service_dependency", 0.8).relationship_key
    )
    assert (
        relation("a", "b", "anomaly_cooccurrence", 0.8).relationship_key
        == relation("b", "a", "anomaly_cooccurrence", 0.8).relationship_key
    )
