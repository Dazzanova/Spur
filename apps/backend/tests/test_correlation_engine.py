from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from spur.core.config import Settings
from spur.correlation.anomaly import MetricAnomalyDetector
from spur.correlation.dependencies import aggregate_dependencies, dependencies_from_events
from spur.correlation.deployment import deployment_relationships
from spur.correlation.evidence import fingerprint_event
from spur.correlation.scoring import CorrelationScorer
from spur.correlation.temporal import temporal_relationships
from spur.correlation.trace_graph import trace_relationships
from spur.telemetry.schemas import MetricObservation, MetricSeries, NormalizedEvent

BASE_TIME = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


def event(
    event_id: str,
    seconds: int,
    event_type: str = "trace_span",
    service: str = "simulator-checkout",
    **kwargs: object,
) -> NormalizedEvent:
    source = str(kwargs.pop("source", "tempo" if event_type == "trace_span" else "prometheus"))
    return NormalizedEvent(
        event_id=event_id,
        event_type=event_type,
        timestamp=BASE_TIME + timedelta(seconds=seconds),
        ingested_at=BASE_TIME + timedelta(seconds=seconds + 1),
        service_name=service,
        source=source,
        **kwargs,
    )


def test_normalized_event_rejects_naive_timestamps() -> None:
    with pytest.raises(ValidationError, match="timestamps must include a timezone"):
        NormalizedEvent(
            event_id="event",
            event_type="log",
            timestamp=datetime(2026, 12, 15),
            ingested_at=BASE_TIME,
            source="loki",
        )


def test_anomaly_detector_uses_baseline_and_requires_enough_points() -> None:
    settings = Settings(
        _env_file=None,
        correlation_min_baseline_points=3,
        correlation_min_current_points=2,
    )
    incident_start = BASE_TIME + timedelta(minutes=5)
    series = MetricSeries(
        metric_name="latency_p95",
        service_name="simulator-payment",
        observations=[
            *[
                MetricObservation(
                    metric_name="latency_p95",
                    timestamp=BASE_TIME + timedelta(minutes=index),
                    value=value,
                    service_name="simulator-payment",
                    labels={"job": "simulator-payment"},
                )
                for index, value in enumerate((0.08, 0.09, 0.10, 0.09))
            ],
            *[
                MetricObservation(
                    metric_name="latency_p95",
                    timestamp=incident_start + timedelta(seconds=index * 15),
                    value=value,
                    service_name="simulator-payment",
                    labels={"job": "simulator-payment"},
                )
                for index, value in enumerate((0.95, 1.05, 1.10))
            ],
        ],
    )
    detector = MetricAnomalyDetector(settings)

    anomalies = detector.detect([series], incident_start, incident_start + timedelta(minutes=1))
    assert len(anomalies) == 1
    assert anomalies[0].baseline_mean == pytest.approx(0.09)
    assert anomalies[0].current_mean == pytest.approx(1.0333, rel=1e-3)
    assert anomalies[0].service_name == "simulator-payment"
    assert anomalies[0].baseline_median == pytest.approx(0.09)
    assert anomalies[0].current_median == pytest.approx(1.05)
    assert anomalies[0].baseline_sample_count == 4
    assert anomalies[0].current_sample_count == 3
    assert anomalies[0].detection_method.startswith("median_mad")

    insufficient = MetricSeries(
        metric_name="latency_p95",
        service_name="simulator-payment",
        observations=series.observations[:2],
    )
    assert (
        detector.detect([insufficient], incident_start, incident_start + timedelta(minutes=1)) == []
    )
    _, diagnostics = detector.analyze(
        [insufficient], incident_start, incident_start + timedelta(minutes=1)
    )
    assert diagnostics[0]["status"] == "insufficient_baseline_samples"


def test_latency_analysis_ignores_zero_histogram_samples_and_reports_healthy_status() -> None:
    settings = Settings(
        _env_file=None,
        correlation_min_baseline_points=3,
        correlation_min_current_points=2,
    )
    incident_start = BASE_TIME + timedelta(minutes=5)
    series = MetricSeries(
        metric_name="latency_p95",
        service_name="simulator-payment",
        observations=[
            *[
                MetricObservation(
                    metric_name="latency_p95",
                    timestamp=BASE_TIME + timedelta(minutes=index),
                    value=value,
                    service_name="simulator-payment",
                )
                for index, value in enumerate((0, 0, 0.08, 0.09, 0.10))
            ],
            *[
                MetricObservation(
                    metric_name="latency_p95",
                    timestamp=incident_start + timedelta(seconds=index * 15),
                    value=value,
                    service_name="simulator-payment",
                )
                for index, value in enumerate((0, 0.08, 0.09))
            ],
        ],
    )
    detector = MetricAnomalyDetector(settings)
    anomalies, diagnostics = detector.analyze(
        [series], incident_start, incident_start + timedelta(minutes=1)
    )

    assert anomalies == []
    assert diagnostics[0]["status"] == "no_anomaly_detected"
    assert diagnostics[0]["baseline_sample_count"] == 3
    assert diagnostics[0]["current_sample_count"] == 2


def test_pool_anomaly_uses_repeated_threshold_crossings_not_the_average_alone() -> None:
    settings = Settings(
        _env_file=None,
        correlation_min_baseline_points=3,
        correlation_min_current_points=2,
        correlation_pool_utilization_threshold=0.8,
    )
    incident_start = BASE_TIME + timedelta(minutes=5)
    values = (0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
    series = MetricSeries(
        metric_name="database_pool_utilization",
        service_name="spur-api",
        observations=[
            MetricObservation(
                metric_name="database_pool_utilization",
                timestamp=(BASE_TIME + timedelta(minutes=index))
                if index < 3
                else incident_start + timedelta(seconds=(index - 3) * 15),
                value=value,
                service_name="spur-api",
                labels={"job": "spur-api"},
            )
            for index, value in enumerate(values)
        ],
    )

    anomalies = MetricAnomalyDetector(settings).detect(
        [series], incident_start, incident_start + timedelta(minutes=1)
    )

    assert len(anomalies) == 1
    assert anomalies[0].current_mean == pytest.approx(0.75)
    assert anomalies[0].current_peak == 1.0
    assert anomalies[0].threshold_observation_count == 3
    assert anomalies[0].severity == "critical"
    assert "3/4 samples met" in anomalies[0].explanation


def test_latency_detector_honors_configured_minimum_delta() -> None:
    settings = Settings(
        _env_file=None,
        correlation_min_baseline_points=2,
        correlation_min_current_points=2,
        correlation_min_latency_delta_seconds=0.005,
        correlation_relative_change_threshold=0.1,
    )
    incident_start = BASE_TIME + timedelta(minutes=2)
    series = MetricSeries(
        metric_name="latency_p95",
        service_name="simulator-payment",
        observations=[
            MetricObservation(
                metric_name="latency_p95",
                timestamp=BASE_TIME + timedelta(minutes=index),
                value=value,
                service_name="simulator-payment",
                labels={"job": "simulator-payment"},
            )
            for index, value in enumerate((0.08, 0.08, 0.09, 0.09))
        ],
    )

    anomalies = MetricAnomalyDetector(settings).detect(
        [series], incident_start, incident_start + timedelta(minutes=1)
    )
    assert len(anomalies) == 1


def test_temporal_correlation_includes_window_boundary_but_not_outside() -> None:
    left = event(
        "anomaly-1",
        0,
        event_type="metric_anomaly",
        service="simulator-payment",
        attributes={"metric.name": "latency_p95"},
    )
    boundary = event(
        "anomaly-2",
        120,
        event_type="metric_anomaly",
        service="simulator-payment",
        attributes={"metric.name": "error_rate"},
    )
    outside = event(
        "anomaly-3",
        241,
        event_type="metric_anomaly",
        service="simulator-payment",
        attributes={"metric.name": "request_rate"},
    )
    results = temporal_relationships([left, outside, boundary], 120, CorrelationScorer())

    assert len(results) == 1
    assert results[0].target_event_id == "anomaly-2"
    assert results[0].component_scores["temporal"] == 0
    assert "not establish causation" in results[0].explanation


def test_temporal_candidate_cap_prioritizes_failed_spans_over_nearby_error_logs() -> None:
    anomaly = event(
        "payment-error-rate",
        0,
        event_type="metric_anomaly",
        service="simulator-payment",
        attributes={"metric.name": "error_rate"},
        classification="calculated",
    )
    nearby_log = event(
        "nearby-error-log",
        1,
        event_type="log",
        service="simulator-payment",
        source="loki",
        severity="ERROR",
    )
    failed_span = event(
        "failed-payment-span",
        10,
        event_type="trace_span",
        service="simulator-payment",
        attributes={"http.response.status_code": 503},
    )
    unrelated = event(
        "unrelated-inventory-failure",
        1,
        event_type="trace_span",
        service="simulator-inventory",
        attributes={"http.response.status_code": 503},
    )

    relationships = temporal_relationships(
        [anomaly, nearby_log, failed_span, unrelated],
        120,
        CorrelationScorer(),
        max_candidates_per_anomaly=1,
    )

    assert len(relationships) == 1
    assert relationships[0].target_event_id == "failed-payment-span"


def test_trace_relationships_require_parent_id_and_produce_dependency() -> None:
    parent = event(
        "checkout-span",
        0,
        service="simulator-checkout",
        trace_id="trace-a",
        span_id="span-a",
    )
    child = event(
        "payment-span",
        2,
        service="simulator-payment",
        trace_id="trace-a",
        span_id="span-b",
        parent_span_id="span-a",
        attributes={"duration_ms": 1600.0, "http.response.status_code": 503},
    )
    unrelated = event(
        "unrelated-span",
        1,
        service="simulator-payment",
        trace_id="trace-b",
        span_id="span-c",
        parent_span_id="missing-parent",
    )
    results = trace_relationships([parent, child, unrelated], CorrelationScorer())

    assert {item.relationship_type for item in results} == {
        "service_dependency",
        "parent_child_span",
    }
    edge = dependencies_from_events([parent, child, unrelated])
    assert len(edge) == 1
    assert edge[0].source_service == "simulator-checkout"
    assert edge[0].target_service == "simulator-payment"
    assert edge[0].request_failed is True
    assert edge[0].duration_ms == 1600.0
    aggregate = aggregate_dependencies(edge)[0]
    assert aggregate["request_count"] == 1
    assert aggregate["failed_request_count"] == 1


def test_trace_relevance_increases_for_slow_or_failed_downstream_spans() -> None:
    healthy_parent = event(
        "healthy-parent", 0, service="simulator-checkout", trace_id="healthy", span_id="h-parent"
    )
    healthy_child = event(
        "healthy-child",
        1,
        service="simulator-payment",
        trace_id="healthy",
        span_id="h-child",
        parent_span_id="h-parent",
        attributes={"duration_ms": 20.0, "http.response.status_code": 200},
    )
    slow_parent = event(
        "slow-parent", 0, service="simulator-checkout", trace_id="slow", span_id="s-parent"
    )
    slow_child = event(
        "slow-child",
        1,
        service="simulator-payment",
        trace_id="slow",
        span_id="s-child",
        parent_span_id="s-parent",
        attributes={"duration_ms": 1_600.0, "http.response.status_code": 200},
    )

    relationships = trace_relationships(
        [healthy_parent, healthy_child, slow_parent, slow_child], CorrelationScorer()
    )
    dependency_by_target = {
        item.target_event_id: item
        for item in relationships
        if item.relationship_type == "service_dependency"
    }

    assert (
        dependency_by_target["slow-child"].strength
        > dependency_by_target["healthy-child"].strength
    )
    assert dependency_by_target["slow-child"].component_scores["anomaly"] == 1.0
    assert dependency_by_target["healthy-child"].component_scores["anomaly"] == 0.0


def test_cross_signal_anomaly_edge_outranks_a_same_service_parent_edge() -> None:
    pool_anomaly = event(
        "pool-anomaly",
        0,
        event_type="metric_anomaly",
        service="spur-api",
        attributes={
            "metric.name": "database_pool_utilization",
            "current_mean": 0.75,
            "current_peak": 1.0,
            "relative_change": 1.0,
        },
        classification="calculated",
    )
    parent = event(
        "ready-parent",
        9,
        service="spur-api",
        trace_id="readiness",
        span_id="parent",
        attributes={"http.response.status_code": 200},
    )
    failed_child = event(
        "ready-failure",
        10,
        service="spur-api",
        trace_id="readiness",
        span_id="child",
        parent_span_id="parent",
        attributes={"duration_ms": 1_000.0, "http.response.status_code": 503},
    )
    scorer = CorrelationScorer()

    temporal = temporal_relationships(
        [pool_anomaly, parent, failed_child], 120, scorer
    )[0]
    parent_child = next(
        item
        for item in trace_relationships([parent, failed_child], scorer)
        if item.relationship_type == "parent_child_span"
    )

    assert temporal.relationship_type == "temporal_relation"
    assert temporal.strength > parent_child.strength
    assert temporal.component_scores["relationship_context"] == 0.85
    assert parent_child.component_scores["relationship_context"] == 0.4


def test_pool_anomaly_peak_contributes_to_relevance_score() -> None:
    pool_anomaly = event(
        "pool-anomaly",
        0,
        event_type="metric_anomaly",
        service="spur-api",
        attributes={
            "metric.name": "database_pool_utilization",
            "current_mean": 2 / 3,
            "current_peak": 1.0,
            "relative_change": 1.0,
        },
    )

    assert CorrelationScorer.anomaly_component(pool_anomaly) == 1.0


def test_deployment_association_is_post_deploy_same_service_only() -> None:
    deployment = event(
        "deploy-1",
        0,
        event_type="deployment",
        service="simulator-payment",
        source="deployment_store",
        attributes={"deployment.new_version": "1.1.0"},
    )
    payment_anomaly = event(
        "payment-error",
        4,
        event_type="metric_anomaly",
        service="simulator-payment",
    )
    checkout_anomaly = event(
        "checkout-error",
        5,
        event_type="metric_anomaly",
        service="simulator-checkout",
    )
    prior = event(
        "before-deploy",
        -2,
        event_type="metric_anomaly",
        service="simulator-payment",
    )
    relationships = deployment_relationships(
        [deployment, payment_anomaly, checkout_anomaly, prior],
        30,
        CorrelationScorer(),
    )
    assert [(item.source_event_id, item.target_event_id) for item in relationships] == [
        ("deploy-1", "payment-error")
    ]
    assert "not proof" in relationships[0].explanation


def test_scoring_is_bounded_weighted_and_reproducible() -> None:
    scorer = CorrelationScorer({"temporal": 1.0, "trace": 3.0})
    assert scorer.score({"temporal": 1.0, "trace": 0.0}) == 0.25
    assert scorer.score({"temporal": 1.0, "unknown": 1.0}) == 1.0
    assert scorer.score({"temporal": 5.0}) == 1.0
    assert scorer.temporal_component(-1, 10) == 0.0
    assert scorer.temporal_component(11, 10) == 0.0


def test_log_trace_ids_create_explicit_same_trace_relationship() -> None:
    log = event(
        "log-event",
        1,
        event_type="log",
        service="simulator-payment",
        trace_id="trace-a",
        span_id="span-b",
        source="loki",
    )
    span = event(
        "span-event",
        0,
        service="simulator-payment",
        trace_id="trace-a",
        span_id="span-b",
    )

    relations = trace_relationships([log, span], CorrelationScorer())
    assert len(relations) == 1
    assert relations[0].relationship_type == "same_trace"
    assert relations[0].method == "trace_and_span_id"


def test_evidence_fingerprint_uses_stable_event_id_not_ingestion_time() -> None:
    first = event("stable-log-id", 10, event_type="log", service="simulator-payment")
    later_ingestion = first.model_copy(update={"ingested_at": BASE_TIME + timedelta(hours=1)})
    assert fingerprint_event(first) == fingerprint_event(later_ingestion)
