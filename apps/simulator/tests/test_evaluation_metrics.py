from datetime import UTC, datetime, timedelta

from simulator.evaluation_metrics import ranking_metrics, relationship_key, relevant_relationships

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


def item(
    event_id: str,
    event_type: str,
    service: str,
    *,
    seconds: int = 0,
    trace_id: str | None = None,
    span_id: str | None = None,
    parent_span_id: str | None = None,
    attributes: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "event_id": event_id,
        "event_type": event_type,
        "service_name": service,
        "timestamp": (NOW + timedelta(seconds=seconds)).isoformat(),
        "trace_id": trace_id,
        "span_id": span_id,
        "parent_span_id": parent_span_id,
        "attributes": attributes or {},
    }


def test_ranking_metrics_compute_precision_recall_mrr_and_ndcg() -> None:
    metrics = ranking_metrics(
        ["noise", "relevant-a", "relevant-b"], {"relevant-a", "relevant-b"}, 3
    )
    assert metrics["precision_at_k"] == 2 / 3
    assert metrics["recall_at_k"] == 1.0
    assert metrics["mean_reciprocal_rank"] == 0.5
    assert metrics["ndcg_at_k"] is not None
    assert 0 < metrics["ndcg_at_k"] < 1


def test_relevance_labels_match_exact_trace_dependency_not_coincident_events() -> None:
    evidence = [
        item("checkout", "trace_span", "simulator-checkout", trace_id="trace", span_id="a"),
        item(
            "payment",
            "trace_span",
            "simulator-payment",
            seconds=2,
            trace_id="trace",
            span_id="b",
            parent_span_id="a",
        ),
        item("inventory", "trace_span", "simulator-inventory", trace_id="other", span_id="c"),
    ]
    labels = [
        {
            "name": "checkout payment dependency",
            "rule": "direct_parent_child",
            "relationship_type": "service_dependency",
            "source_service": "simulator-checkout",
            "target_service": "simulator-payment",
        }
    ]
    relevant = relevant_relationships(labels, evidence)
    assert set(relevant) == {relationship_key("service_dependency", "checkout", "payment")}


def test_direct_trace_relevance_can_require_a_failed_target_span() -> None:
    evidence = [
        item("gateway", "trace_span", "simulator-gateway", trace_id="ok", span_id="g"),
        item(
            "success",
            "trace_span",
            "simulator-checkout",
            trace_id="ok",
            span_id="c",
            parent_span_id="g",
            attributes={"http.response.status_code": 200},
        ),
        item("failed-gateway", "trace_span", "simulator-gateway", trace_id="failed", span_id="fg"),
        item(
            "failed-checkout",
            "trace_span",
            "simulator-checkout",
            trace_id="failed",
            span_id="fc",
            parent_span_id="fg",
            attributes={"http.response.status_code": 503},
        ),
    ]
    labels = [
        {
            "name": "failed checkout via gateway",
            "rule": "direct_parent_child",
            "relationship_type": "service_dependency",
            "source_service": "simulator-gateway",
            "target_service": "simulator-checkout",
            "minimum_status_code": 500,
        }
    ]

    relevant = relevant_relationships(labels, evidence)

    assert relevant == {
        relationship_key("service_dependency", "failed-gateway", "failed-checkout"):
            {"name": "failed checkout via gateway", "relationship_type": "service_dependency"}
    }


def test_relevance_labels_require_symptoms_and_ignore_out_of_window_deployments() -> None:
    evidence = [
        item(
            "anomaly",
            "metric_anomaly",
            "simulator-payment",
            attributes={"metric.name": "latency_p95"},
        ),
        item("slow", "trace_span", "simulator-payment", seconds=8, attributes={"duration_ms": 900}),
        item("deploy", "deployment", "simulator-payment", seconds=-2_000),
        item(
            "failure",
            "trace_span",
            "simulator-payment",
            seconds=10,
            attributes={"http.response.status_code": 503},
        ),
        item("unrelated", "log", "simulator-inventory", seconds=1_000),
    ]
    labels = [
        {
            "name": "slow payment symptom",
            "rule": "anomaly_to_symptom",
            "relationship_type": "temporal_relation",
            "anomaly_service": "simulator-payment",
            "anomaly_metric": "latency_p95",
            "symptom_service": "simulator-payment",
            "symptom_event_type": "trace_span",
            "minimum_duration_ms": 500,
            "window_seconds": 120,
        },
        {
            "name": "recent payment deployment failure",
            "rule": "deployment_to_failure",
            "relationship_type": "deployment_association",
            "deployment_service": "simulator-payment",
            "target_service": "simulator-payment",
            "target_event_type": "trace_span",
            "minimum_status_code": 500,
            "window_seconds": 30,
        },
    ]
    relevant = relevant_relationships(labels, evidence)
    assert set(relevant) == {relationship_key("temporal_relation", "anomaly", "slow")}


def test_missing_relevance_denominator_is_reported_as_not_applicable() -> None:
    metrics = ranking_metrics(["unrelated"], set(), 10)
    assert metrics["precision_at_k"] == 0.0
    assert metrics["recall_at_k"] is None
    assert metrics["mean_reciprocal_rank"] == 0.0
    assert metrics["ndcg_at_k"] is None
