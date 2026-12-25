"""Evaluate a stored correlation run against isolated evidence-relevance labels."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from simulator.evaluation_metrics import ranking_metrics, relevant_relationships

ROOT = Path(__file__).resolve().parents[1]
GROUND_TRUTH_PATH = ROOT / "apps/simulator/evaluation/ground_truth/scenarios.json"


def fetch_json(client: httpx.Client, url: str) -> Any:
    response = client.get(url)
    response.raise_for_status()
    return response.json()


def fetch_collection(
    client: httpx.Client, url: str, limit: int
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    offset = 0
    while offset <= 10_000:
        response = client.get(url, params={"limit": limit, "offset": offset})
        response.raise_for_status()
        page = response.json()
        if not isinstance(page, list):
            raise TypeError(f"Expected a list response from {url}")
        items.extend(item for item in page if isinstance(item, dict))
        if len(page) < limit:
            return items
        offset += limit
    raise ValueError(f"Pagination limit exceeded for {url}")


def fetch_graph(
    client: httpx.Client, base: str, incident_id: str, run_id: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    items: list[dict[str, Any]] = []
    offset = 0
    limit = 200
    metadata: dict[str, Any] = {}
    total = 0
    while offset <= 10_000:
        response = client.get(
            f"{base}/api/v1/incidents/{incident_id}/graph",
            params={"run_id": run_id, "limit": limit, "offset": offset},
        )
        response.raise_for_status()
        page = response.json()
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            raise TypeError("Expected a paginated graph response")
        metadata = (
            page.get("metadata", {}) if isinstance(page.get("metadata"), dict) else {}
        )
        total = int(page.get("total", 0))
        items.extend(item for item in page["items"] if isinstance(item, dict))
        if not page["items"] or len(items) >= total:
            return items, metadata
        offset += limit
    raise ValueError("Graph pagination limit exceeded")


def related_services(scenario: str, expected_service: str) -> set[str]:
    if scenario in {"payment_latency", "deployment_regression"}:
        return {expected_service, "simulator-checkout", "simulator-gateway"}
    return {expected_service}


def scenario_checks(
    scenario: str, evidence: list[dict[str, Any]], relationships: list[dict[str, Any]]
) -> dict[str, bool]:
    evidence_by_id = {item.get("id"): item for item in evidence}

    def has_metric(metric: str, service: str) -> bool:
        return any(
            item.get("event_type") == "metric_anomaly"
            and item.get("service_name") == service
            and item.get("attributes", {}).get("metric.name") == metric
            for item in evidence
        )

    def has_span(service: str, predicate: Any) -> bool:
        return any(
            item.get("event_type") == "trace_span"
            and item.get("service_name") == service
            and predicate(item)
            for item in evidence
        )

    def has_dependency(source_service: str, target_service: str) -> bool:
        return any(
            item.get("relationship_type") == "service_dependency"
            and evidence_by_id.get(item.get("source_evidence_id"), {}).get(
                "service_name"
            )
            == source_service
            and evidence_by_id.get(item.get("target_evidence_id"), {}).get(
                "service_name"
            )
            == target_service
            for item in relationships
        )

    def status_code(item: dict[str, Any]) -> int:
        attributes = item.get("attributes", {})
        if not isinstance(attributes, dict):
            return 0
        try:
            return int(
                attributes.get(
                    "http.response.status_code", attributes.get("http.status_code", 0)
                )
            )
        except (TypeError, ValueError):
            return 0

    if scenario == "payment_latency":
        return {
            "payment_latency_anomaly": has_metric("latency_p95", "simulator-payment"),
            "checkout_latency_anomaly": has_metric("latency_p95", "simulator-checkout"),
            "checkout_to_payment_trace_dependency": has_dependency(
                "simulator-checkout", "simulator-payment"
            ),
            "slow_payment_span": has_span(
                "simulator-payment",
                lambda item: (
                    float(item.get("attributes", {}).get("duration_ms", 0)) >= 500
                ),
            ),
        }
    if scenario == "checkout_database_pool_exhaustion":
        return {
            "checkout_pool_anomaly": has_metric(
                "simulator_database_pool_utilization", "simulator-checkout"
            ),
            "checkout_failure_evidence": has_span(
                "simulator-checkout", lambda item: status_code(item) >= 500
            ),
        }
    if scenario == "database_pool_exhaustion":
        return {
            "spur_api_pool_anomaly": has_metric(
                "database_pool_utilization", "spur-api"
            ),
            "spur_api_failure_evidence": has_span(
                "spur-api", lambda item: status_code(item) >= 500
            )
            or any(
                item.get("service_name") == "spur-api"
                and str(item.get("severity", "")).upper() in {"ERROR", "CRITICAL"}
                for item in evidence
            ),
        }
    return {
        "payment_deployment_event": any(
            item.get("event_type") == "deployment"
            and item.get("service_name") == "simulator-payment"
            for item in evidence
        ),
        "payment_error_rate_anomaly": has_metric("error_rate", "simulator-payment"),
        "checkout_error_rate_anomaly": has_metric("error_rate", "simulator-checkout"),
        "payment_failure_evidence": has_span(
            "simulator-payment", lambda item: status_code(item) >= 500
        ),
        "checkout_failure_evidence": has_span(
            "simulator-checkout", lambda item: status_code(item) >= 500
        ),
    }


def relationship_is_structurally_valid(
    relationship: dict[str, Any], evidence_by_id: dict[str, dict[str, Any]]
) -> bool:
    source = evidence_by_id.get(relationship.get("source_evidence_id"))
    target = evidence_by_id.get(relationship.get("target_evidence_id"))
    if source is None or target is None:
        return False
    kind = relationship.get("relationship_type")
    if kind in {"parent_child_span", "service_dependency"}:
        return (
            source.get("event_type") == "trace_span"
            and target.get("event_type") == "trace_span"
            and source.get("trace_id") == target.get("trace_id")
            and target.get("parent_span_id") == source.get("span_id")
            and (
                kind != "service_dependency"
                or source.get("service_name") != target.get("service_name")
            )
        )
    if kind == "same_trace":
        return bool(
            source.get("trace_id") and source.get("trace_id") == target.get("trace_id")
        )
    if kind == "anomaly_cooccurrence":
        return source.get("event_type") == target.get("event_type") == "metric_anomaly"
    if kind in {"deployment_association", "temporal_relation"}:
        try:
            source_time = datetime.fromisoformat(
                str(source["timestamp"])
            )
            target_time = datetime.fromisoformat(
                str(target["timestamp"])
            )
        except (KeyError, TypeError, ValueError):
            return False
        elapsed = abs((target_time - source_time).total_seconds())
        if kind == "deployment_association":
            return (
                source.get("event_type") == "deployment"
                and source.get("service_name") == target.get("service_name")
                and 0 <= (target_time - source_time).total_seconds() <= 30 * 60
            )
        return elapsed <= 120 and (
            source.get("event_type") == "metric_anomaly"
            or target.get("event_type") == "metric_anomaly"
        )
    return False


def evaluate(
    api_url: str, scenario: str, incident_id: str, run_id: str, k: int = 10
) -> dict[str, Any]:
    base = api_url.rstrip("/")
    with httpx.Client(timeout=httpx.Timeout(15.0)) as client:
        run = fetch_json(client, f"{base}/api/v1/incidents/{incident_id}/runs/{run_id}")
        evidence = fetch_collection(
            client, f"{base}/api/v1/incidents/{incident_id}/evidence", 500
        )
        relationships, graph_metadata = fetch_graph(client, base, incident_id, run_id)
        timeline = fetch_json(
            client, f"{base}/api/v1/incidents/{incident_id}/timeline?run_id={run_id}"
        )

    truth = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    scenario_truth = truth["scenarios"][scenario]
    expected_service = scenario_truth["expected_affected_service"]
    relevant_services = related_services(scenario, expected_service)
    relevant_evidence_count = sum(
        item.get("service_name") in relevant_services for item in evidence
    )
    evidence_precision = relevant_evidence_count / len(evidence) if evidence else None
    checks = scenario_checks(scenario, evidence, relationships)
    evidence_coverage = sum(checks.values()) / len(checks) if checks else None

    labels = scenario_truth.get("relevance_labels", [])
    labeled = relevant_relationships(labels, evidence)
    relevant_keys = set(labeled)
    ranked_keys = [str(item.get("relationship_key", "")) for item in relationships]
    overall_ranking = ranking_metrics(ranked_keys, relevant_keys, k)

    # Evaluation-only candidate replay: operational code receives only telemetry. Ground-truth
    # labels are consulted below, after candidate keys have been generated from evidence.
    backend_source = str(ROOT / "apps/backend/src")
    if backend_source not in sys.path:
        sys.path.insert(0, backend_source)
    from spur.correlation.graph import _rank_key
    from spur.correlation.relationships import generate_relationship_candidates
    from spur.correlation.scoring import CorrelationScorer
    from spur.telemetry.schemas import NormalizedEvent

    event_fields = {
        "event_id",
        "event_type",
        "timestamp",
        "ingested_at",
        "service_name",
        "environment",
        "severity",
        "trace_id",
        "span_id",
        "parent_span_id",
        "source",
        "classification",
        "message",
        "resource_attributes",
        "attributes",
        "source_reference",
    }
    normalized_events = [
        NormalizedEvent.model_validate(
            {key: value for key, value in item.items() if key in event_fields}
        )
        for item in evidence
    ]
    score_config = graph_metadata.get("scoring", {})
    weights = score_config.get("weights", {}) if isinstance(score_config, dict) else {}
    scoring = CorrelationScorer(weights if isinstance(weights, dict) else None)
    windows = graph_metadata.get("analysis_windows", {})
    windows = windows if isinstance(windows, dict) else {}
    raw_candidates = generate_relationship_candidates(
        normalized_events,
        int(windows.get("temporal_window_seconds", 120)),
        int(windows.get("deployment_window_minutes", 30)),
        scoring,
        max_candidates=int(graph_metadata.get("max_candidates", 20_000)),
        temporal_candidates_per_anomaly=int(
            windows.get("temporal_candidates_per_anomaly", 20)
        ),
    )
    raw_candidate_keys = [candidate.relationship_key for candidate in raw_candidates]
    unique_candidates: dict[str, Any] = {}
    for candidate in raw_candidates:
        previous = unique_candidates.get(candidate.relationship_key)
        if previous is None or _rank_key(candidate) < _rank_key(previous):
            unique_candidates[candidate.relationship_key] = candidate
    candidate_ranked = sorted(unique_candidates.values(), key=_rank_key)
    candidate_ranked_keys = [
        candidate.relationship_key for candidate in candidate_ranked
    ]
    generated_keys = set(raw_candidate_keys)
    unique_keys = set(candidate_ranked_keys)
    candidate_recall = (
        len(generated_keys & relevant_keys) / len(relevant_keys)
        if relevant_keys
        else None
    )
    deduplicated_recall = (
        len(unique_keys & relevant_keys) / len(relevant_keys) if relevant_keys else None
    )
    candidate_ranking = ranking_metrics(candidate_ranked_keys, relevant_keys, k)
    metric_diagnostic_items = graph_metadata.get("metric_diagnostics", {}).get(
        "items", []
    )
    diagnostic_status_counts = Counter(
        str(item.get("status", "unknown"))
        for item in metric_diagnostic_items
        if isinstance(item, dict)
    )
    source_counts = Counter(str(item.get("source", "unknown")) for item in evidence)
    evidence_checks = {
        name: passed for name, passed in checks.items() if "dependency" not in name
    }
    raw_evidence_coverage = (
        sum(evidence_checks.values()) / len(evidence_checks)
        if evidence_checks
        else None
    )
    all_types = sorted(
        {str(item.get("relationship_type", "unknown")) for item in relationships}
        | {value["relationship_type"] for value in labeled.values()}
    )
    per_type: dict[str, Any] = {}
    for relationship_type in all_types:
        type_ranked = [
            str(item.get("relationship_key", ""))
            for item in relationships
            if item.get("relationship_type") == relationship_type
        ]
        type_relevant = {
            key
            for key, label in labeled.items()
            if label["relationship_type"] == relationship_type
        }
        per_type[relationship_type] = ranking_metrics(type_ranked, type_relevant, k)

    stage_recall_by_type: dict[str, Any] = {}
    final_keys_by_type: dict[str, set[str]] = {}
    for item in relationships:
        final_keys_by_type.setdefault(str(item.get("relationship_type", "unknown")), set()).add(
            str(item.get("relationship_key", ""))
        )
    for relationship_type in all_types:
        type_relevant = {
            key
            for key, label in labeled.items()
            if label["relationship_type"] == relationship_type
        }
        generated = {
            candidate.relationship_key
            for candidate in raw_candidates
            if candidate.relationship_type == relationship_type
        }
        unique_generated = {
            key
            for key, candidate in unique_candidates.items()
            if candidate.relationship_type == relationship_type
        }
        stage_recall_by_type[relationship_type] = {
            "known_relevant": len(type_relevant),
            "candidate_generation_recall": (
                len(generated & type_relevant) / len(type_relevant) if type_relevant else None
            ),
            "deduplicated_candidate_recall": (
                len(unique_generated & type_relevant) / len(type_relevant)
                if type_relevant
                else None
            ),
            "post_pruning_recall": (
                len(final_keys_by_type.get(relationship_type, set()) & type_relevant)
                / len(type_relevant)
                if type_relevant
                else None
            ),
        }

    evidence_by_id = {item.get("id"): item for item in evidence}
    structurally_valid = sum(
        relationship_is_structurally_valid(item, evidence_by_id)
        for item in relationships
    )
    timeline_pairs = max(0, len(timeline) - 1)
    ordered_pairs = sum(
        timeline[index].get("occurred_at", "")
        <= timeline[index + 1].get("occurred_at", "")
        for index in range(timeline_pairs)
    )
    event_ids = [item.get("event_id") for item in evidence]
    duplicate_evidence_rate = (
        (len(event_ids) - len(set(event_ids))) / len(event_ids) if event_ids else 0.0
    )
    total_candidates = int(graph_metadata.get("total_candidates", 0))
    deduplicated = int(graph_metadata.get("deduplicated_candidates", 0))
    deduplication_rate = deduplicated / total_candidates if total_candidates else 0.0
    truncated = bool(graph_metadata.get("truncated", False))
    started = run.get("started_at")
    finished = run.get("finished_at")
    execution_ms = None
    if started and finished:
        execution_ms = round(
            (
                datetime.fromisoformat(str(finished))
                - datetime.fromisoformat(str(started))
            ).total_seconds()
            * 1_000,
            2,
        )

    return {
        "report_id": str(uuid.uuid4()),
        "scenario": scenario,
        "incident_id": incident_id,
        "correlation_run_id": run_id,
        "run_status": run.get("status"),
        "metrics": {
            "evidence_retrieval_precision": evidence_precision,
            "evidence_retrieval_precision_definition": (
                "service/request-path relevance heuristic; not verified root-cause accuracy"
            ),
            "evidence_coverage": evidence_coverage,
            "raw_evidence_coverage": raw_evidence_coverage,
            "evidence_by_source": dict(sorted(source_counts.items())),
            "metric_diagnostic_status_counts": dict(
                sorted(diagnostic_status_counts.items())
            ),
            "scenario_checks": checks,
            "precision_at_k": overall_ranking["precision_at_k"],
            "recall_at_k": overall_ranking["recall_at_k"],
            "mean_reciprocal_rank": overall_ranking["mean_reciprocal_rank"],
            "ndcg_at_k": overall_ranking["ndcg_at_k"],
            "k": k,
            "known_relevant_relationships": overall_ranking[
                "known_relevant_relationships"
            ],
            "relevant_retrieved_at_k": overall_ranking["relevant_retrieved_at_k"],
            "ranking_by_relationship_type": per_type,
            "stage_recall_by_relationship_type": stage_recall_by_type,
            "candidate_generation_recall": candidate_recall,
            "deduplicated_candidate_recall": deduplicated_recall,
            "candidate_ranking_at_k": candidate_ranking,
            "post_pruning_recall_at_k": overall_ranking["recall_at_k"],
            "candidate_relationship_count": len(raw_candidates),
            "unique_candidate_relationship_count": len(unique_candidates),
            "duplicate_candidate_relationship_count": len(raw_candidates)
            - len(unique_candidates),
            "deduplication_rate": deduplication_rate,
            "duplicate_evidence_rate": duplicate_evidence_rate,
            "truncation_rate": 1.0 if truncated else 0.0,
            "structural_relationship_validity": (
                structurally_valid / len(relationships) if relationships else None
            ),
            "timeline_ordering_accuracy": ordered_pairs / timeline_pairs
            if timeline_pairs
            else 1.0,
            "correlation_execution_latency_ms": execution_ms,
            "ranking_latency_ms": graph_metadata.get("ranking_latency_ms"),
        },
        "graph": graph_metadata,
        "counts": {
            "evidence": len(evidence),
            "relationships_returned": len(relationships),
            "relationships_total": int(
                graph_metadata.get("retained_relationships", len(relationships))
            ),
            "timeline_entries": len(timeline),
            "known_relevant_relationships": len(relevant_keys),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "scenario",
        choices=[
            "payment_latency",
            "database_pool_exhaustion",
            "checkout_database_pool_exhaustion",
            "deployment_regression",
        ],
    )
    parser.add_argument("incident_id")
    parser.add_argument("run_id")
    parser.add_argument("--api-url", default="http://localhost:8000")
    parser.add_argument("--k", type=int, default=10)
    args = parser.parse_args()
    report = evaluate(
        args.api_url, args.scenario, args.incident_id, args.run_id, args.k
    )
    output_dir = ROOT / "apps/simulator/evaluation/runs"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"correlation-eval-{report['report_id']}.json"
    output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(output_path), **report}, indent=2))


if __name__ == "__main__":
    main()
