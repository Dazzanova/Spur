import logging
import uuid
from datetime import UTC, datetime, timedelta

from opentelemetry import metrics
from sqlalchemy import delete, select

from spur.core.config import Settings
from spur.correlation.anomaly import MetricAnomalyDetector
from spur.correlation.evidence import evidence_row, fingerprint_event, json_safe
from spur.correlation.relationships import rank_evidence_graph
from spur.correlation.scoring import CorrelationScorer, ScoredRelationship
from spur.correlation.timeline import timeline_entry
from spur.database.connection import engine
from spur.database.session import SessionFactory
from spur.models import (
    Correlation,
    CorrelationRun,
    EvidenceItem,
    Incident,
    MetricAnomalyRecord,
    TimelineEntry,
)
from spur.telemetry.collectors.deployments import collect_deployment_events
from spur.telemetry.collectors.loki import LokiConnector
from spur.telemetry.collectors.prometheus import MetricQuery, PrometheusConnector
from spur.telemetry.collectors.tempo import TempoConnector
from spur.telemetry.normalization.metrics import normalize_metric_anomaly
from spur.telemetry.normalization.traces import span_to_event
from spur.telemetry.schemas import MetricAnomaly, MetricSeries, NormalizedEvent

logger = logging.getLogger(__name__)
_meter = metrics.get_meter("spur.correlation")
CANDIDATES_GENERATED = _meter.create_counter(
    "spur_correlation_candidates_generated",
    description="Correlation candidates generated",
    unit="relationships",
)
RELATIONSHIPS_RETAINED = _meter.create_counter(
    "spur_correlation_relationships_retained",
    description="Relationships retained",
    unit="relationships",
)
RELATIONSHIPS_PRUNED = _meter.create_counter(
    "spur_correlation_relationships_pruned",
    description="Relationships removed during graph selection",
    unit="relationships",
)
RANKING_DURATION = _meter.create_histogram(
    "spur_correlation_ranking_duration_seconds",
    description="Evidence relationship ranking duration",
    unit="s",
)


async def execute_correlation(run_id: uuid.UUID) -> dict[str, object]:
    settings = Settings()
    async with SessionFactory() as session:
        run = await session.get(CorrelationRun, run_id)
        if run is None:
            return {"status": "missing", "run_id": str(run_id)}
        incident = await session.get(Incident, run.incident_id)
        if incident is None:
            run.status = "failed"
            run.finished_at = datetime.now(UTC)
            run.connector_errors = {"correlation": ["incident record not found"]}
            await session.commit()
            return {"status": run.status, "run_id": str(run_id)}
        run.status = "running"
        run.started_at = datetime.now(UTC)
        await session.commit()
        incident_id = incident.id
        incident_start = incident.starts_at
        incident_end = incident.ends_at
        incident_service = incident.service_name

    baseline_start = incident_start - timedelta(minutes=settings.correlation_baseline_minutes)
    services = [incident_service] if incident_service else None
    connector_errors: dict[str, list[str]] = {}
    metric_connector_status = "available"
    events: list[NormalizedEvent] = []
    metric_series: list[MetricSeries] = []

    try:
        prometheus = PrometheusConnector(settings)
        try:
            metric_batch = await prometheus.collect(baseline_start, incident_end, services)
            metric_series = metric_batch.records
            if metric_batch.warnings:
                connector_errors["prometheus"] = metric_batch.warnings
                metric_connector_status = "partial"
        except Exception as exc:
            connector_errors["prometheus"] = [str(exc)[:500]]
            metric_connector_status = "unavailable"
            logger.warning("Prometheus evidence collection failed", extra={"error": str(exc)})

        loki = LokiConnector(settings)
        try:
            events.extend(
                await loki.query_logs(
                    baseline_start,
                    incident_end,
                    service_name=incident_service,
                    limit=settings.correlation_max_logs,
                )
            )
        except Exception as exc:
            connector_errors["loki"] = [str(exc)[:500]]
            logger.warning("Loki evidence collection failed", extra={"error": str(exc)})

        tempo = TempoConnector(settings)
        try:
            trace_batch = await tempo.collect(incident_start, incident_end, services)
            events.extend(span_to_event(span) for span in trace_batch.records)
            if trace_batch.warnings:
                connector_errors["tempo"] = trace_batch.warnings
        except Exception as exc:
            connector_errors["tempo"] = [str(exc)[:500]]
            logger.warning("Tempo evidence collection failed", extra={"error": str(exc)})

        try:
            async with SessionFactory() as deployment_session:
                events.extend(
                    await collect_deployment_events(
                        deployment_session,
                        baseline_start,
                        incident_end,
                        [incident_service] if incident_service else None,
                        incident.environment,
                        limit=settings.correlation_max_deployments,
                    )
                )
        except Exception as exc:
            connector_errors["deployments"] = [str(exc)[:500]]
            logger.warning("Deployment evidence collection failed", extra={"error": str(exc)})

        detector = MetricAnomalyDetector(settings)
        anomalies, anomaly_diagnostics = detector.analyze(
            metric_series, incident_start, incident_end
        )
        anomaly_events = [
            normalize_metric_anomaly(anomaly) for anomaly in anomalies
        ]
        expected_metric_names = [
            MetricQuery.REQUEST_RATE.value,
            MetricQuery.LATENCY_P50.value,
            MetricQuery.LATENCY_P95.value,
            MetricQuery.LATENCY_P99.value,
            MetricQuery.ERROR_RATE.value,
        ]
        if incident_service == "spur-api":
            expected_metric_names.append(MetricQuery.DATABASE_POOL_UTILIZATION.value)
        elif incident_service == "simulator-checkout":
            expected_metric_names.append("simulator_database_pool_utilization")
        observed_metric_names = {item.metric_name for item in metric_series}
        for metric_name in expected_metric_names:
            if metric_name not in observed_metric_names:
                anomaly_diagnostics.append(
                    {
                        "metric_name": metric_name,
                        "service_name": incident_service,
                        "status": (
                            "connector_unavailable"
                            if metric_connector_status != "available"
                            else "missing_metric_series"
                        ),
                        "baseline_sample_count": 0,
                        "current_sample_count": 0,
                        "labels": {},
                        "severity": None,
                        "source_reference": {"backend": "prometheus"},
                    }
                )
        events.extend(anomaly_events)
        unique_events = {event.event_id: event for event in events}
        events = sorted(
            unique_events.values(),
            key=lambda event: (event.timestamp, event.event_id),
        )
        ranking_started = datetime.now(UTC)
        graph = rank_evidence_graph(
            events,
            settings.correlation_temporal_window_seconds,
            settings.correlation_deployment_window_minutes,
            CorrelationScorer(settings.correlation_weights()),
            min_score=settings.correlation_min_relationship_score,
            max_relationships=settings.correlation_max_relationships,
            max_per_source=settings.correlation_max_relationships_per_source,
            max_per_type=settings.correlation_max_relationships_per_type,
            max_candidates=settings.correlation_max_candidates,
            temporal_candidates_per_anomaly=settings.correlation_temporal_candidates_per_anomaly,
        )
        ranking_seconds = (datetime.now(UTC) - ranking_started).total_seconds()
        RANKING_DURATION.record(ranking_seconds)
        graph_metadata = dict(graph.metadata)
        graph_metadata["ranking_latency_ms"] = round(ranking_seconds * 1_000, 2)
        graph_metadata["analysis_windows"] = {
            "temporal_window_seconds": settings.correlation_temporal_window_seconds,
            "deployment_window_minutes": settings.correlation_deployment_window_minutes,
            "temporal_candidates_per_anomaly": settings.correlation_temporal_candidates_per_anomaly,
        }
        graph_metadata["metric_diagnostics"] = {
            "connector_status": metric_connector_status,
            "items": anomaly_diagnostics,
            "interpretation": (
                "Missing or insufficient telemetry is not evidence of healthy behavior."
            ),
        }
        graph_metadata["scoring"] = {
            "formula": "weighted mean of relationship-type applicable component scores",
            "weights": settings.correlation_weights(),
            "interpretation": "evidence relevance, not probability of causation",
            "minimum_score": settings.correlation_min_relationship_score,
        }
        type_stats = graph_metadata.get("relationships_by_type", {})
        if isinstance(type_stats, dict):
            for relationship_type, counts in type_stats.items():
                if isinstance(counts, dict):
                    CANDIDATES_GENERATED.add(
                        int(counts.get("candidates", 0)),
                        {"relationship_type": str(relationship_type)},
                    )
                    RELATIONSHIPS_RETAINED.add(
                        int(counts.get("retained", 0)),
                        {"relationship_type": str(relationship_type)},
                    )
        RELATIONSHIPS_PRUNED.add(
            int(graph_metadata.get("threshold_removed", 0)), {"reason": "threshold"}
        )
        RELATIONSHIPS_PRUNED.add(
            int(graph_metadata.get("capacity_removed", 0)), {"reason": "capacity"}
        )
        if graph_metadata.get("candidate_generation_truncated"):
            RELATIONSHIPS_PRUNED.add(
                int(graph_metadata.get("total_candidates", 0))
                - int(graph_metadata.get("max_candidates", 0)),
                {"reason": "candidate_limit"},
            )
        await _persist_results(
            run_id,
            incident_id,
            events,
            anomalies,
            graph.relationships,
            graph_metadata,
            connector_errors,
        )
    except Exception as exc:
        logger.exception("Correlation run failed", extra={"run_id": str(run_id)})
        async with SessionFactory() as session:
            run = await session.get(CorrelationRun, run_id)
            if run is not None:
                run.status = "failed"
                run.finished_at = datetime.now(UTC)
                errors = dict(run.connector_errors)
                errors["correlation"] = [str(exc)[:500]]
                run.connector_errors = json_safe(errors)
                await session.commit()
        return {"status": "failed", "run_id": str(run_id)}

    async with SessionFactory() as session:
        run = await session.get(CorrelationRun, run_id)
        return {
            "status": run.status if run else "missing",
            "run_id": str(run_id),
            "evidence_count": run.evidence_count if run else 0,
            "relationship_count": run.relationship_count if run else 0,
            "anomaly_count": run.anomaly_count if run else 0,
        }


async def _persist_results(
    run_id: uuid.UUID,
    incident_id: uuid.UUID,
    events: list[NormalizedEvent],
    anomalies: list[MetricAnomaly],
    relationships: list[ScoredRelationship],
    graph_metadata: dict[str, object],
    connector_errors: dict[str, list[str]],
) -> None:
    async with SessionFactory() as session:
        run = await session.get(CorrelationRun, run_id)
        if run is None:
            return
        # Retrying a task replaces its run-scoped output rather than appending duplicates.
        await session.execute(delete(Correlation).where(Correlation.run_id == run_id))
        await session.execute(delete(TimelineEntry).where(TimelineEntry.run_id == run_id))
        await session.execute(
            delete(MetricAnomalyRecord).where(MetricAnomalyRecord.run_id == run_id)
        )
        fingerprints = [fingerprint_event(event) for event in events]
        existing_rows = (
            (
                await session.execute(
                    select(EvidenceItem).where(
                        EvidenceItem.incident_id == incident_id,
                        EvidenceItem.fingerprint.in_(fingerprints),
                    )
                )
            )
            .scalars()
            .all()
            if fingerprints
            else []
        )
        by_fingerprint = {row.fingerprint: row for row in existing_rows}
        by_event_id: dict[str, EvidenceItem] = {}
        for event in events:
            fingerprint = fingerprint_event(event)
            row = by_fingerprint.get(fingerprint)
            if row is None:
                row = evidence_row(incident_id, event)
                session.add(row)
                by_fingerprint[fingerprint] = row
            else:
                row.event_id = event.event_id
                row.timestamp = event.timestamp
                row.ingested_at = event.ingested_at
                row.service_name = event.service_name
                row.environment = event.environment
                row.severity = event.severity
                row.trace_id = event.trace_id
                row.span_id = event.span_id
                row.parent_span_id = event.parent_span_id
                row.classification = event.classification
                row.message = event.message
                row.resource_attributes = json_safe(event.resource_attributes)
                row.attributes = json_safe(event.attributes)
                row.source_reference = json_safe(event.source_reference)
            by_event_id[event.event_id] = row
        await session.flush()

        for anomaly in anomalies:
            anomaly_event = next(
                (
                    candidate
                    for candidate in events
                    if candidate.event_type == "metric_anomaly"
                    and candidate.attributes.get("metric.name") == anomaly.metric_name
                    and candidate.service_name == anomaly.service_name
                    and candidate.timestamp == anomaly.timestamp
                    and candidate.attributes.get("labels") == anomaly.labels
                ),
                None,
            )
            if anomaly_event is None:
                continue
            evidence = by_event_id.get(anomaly_event.event_id)
            if evidence is None:
                continue
            session.add(
                MetricAnomalyRecord(
                    incident_id=incident_id,
                    run_id=run_id,
                    evidence_id=evidence.id,
                    metric_name=anomaly.metric_name,
                    service_name=anomaly.service_name,
                    occurred_at=anomaly.timestamp,
                    baseline_mean=anomaly.baseline_mean,
                    current_mean=anomaly.current_mean,
                    relative_change=anomaly.relative_change,
                    z_score=anomaly.z_score,
                    severity=anomaly.severity,
                    labels=json_safe(anomaly.labels),
                    source_reference=json_safe(anomaly.source_reference),
                )
            )

        events_by_id = {event.event_id: event for event in events}
        for relationship in relationships:
            source = by_event_id.get(relationship.source_event_id)
            target = by_event_id.get(relationship.target_event_id)
            source_event = events_by_id.get(relationship.source_event_id)
            target_event = events_by_id.get(relationship.target_event_id)
            if (
                source is None
                or target is None
                or source.id == target.id
                or source_event is None
                or target_event is None
            ):
                continue
            session.add(
                Correlation(
                    incident_id=incident_id,
                    run_id=run_id,
                    source_evidence_id=source.id,
                    target_evidence_id=target.id,
                    relationship_key=relationship.relationship_key,
                    relationship_type=relationship.relationship_type,
                    method=relationship.method,
                    strength=relationship.strength,
                    component_scores=relationship.component_scores,
                    explanation=relationship.explanation,
                    window_start=min(source_event.timestamp, target_event.timestamp),
                    window_end=max(source_event.timestamp, target_event.timestamp),
                )
            )
        for event in events:
            evidence = by_event_id[event.event_id]
            session.add(timeline_entry(run_id, incident_id, evidence))

        run.status = "partial" if connector_errors else "completed"
        run.finished_at = datetime.now(UTC)
        run.connector_errors = json_safe(connector_errors)
        run.graph_metadata = json_safe(graph_metadata)
        run.evidence_count = len(events)
        run.relationship_count = len(relationships)
        run.anomaly_count = len(anomalies)
        await session.commit()


async def dispose_worker_engine() -> None:
    await engine.dispose()
