from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from math import log2
from typing import Any


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _int_attribute(event: dict[str, Any], *names: str) -> int:
    attributes = event.get("attributes", {})
    if not isinstance(attributes, dict):
        return 0
    for name in names:
        try:
            return int(attributes.get(name, 0))
        except (TypeError, ValueError):
            continue
    return 0


def _float_attribute(event: dict[str, Any], name: str) -> float:
    attributes = event.get("attributes", {})
    if not isinstance(attributes, dict):
        return 0.0
    try:
        return float(attributes.get(name, 0.0))
    except (TypeError, ValueError):
        return 0.0


def relationship_key(relationship_type: str, source_event_id: str, target_event_id: str) -> str:
    source, target = source_event_id, target_event_id
    if relationship_type == "anomaly_cooccurrence" and target < source:
        source, target = target, source
    value = f"{relationship_type}\0{source}\0{target}"
    return sha256(value.encode("utf-8")).hexdigest()


def _ordered_pair(
    source: dict[str, Any], target: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    source_time = _timestamp(source.get("timestamp"))
    target_time = _timestamp(target.get("timestamp"))
    if source_time is None or target_time is None:
        return source, target
    if (source_time, str(source.get("event_id", ""))) <= (
        target_time,
        str(target.get("event_id", "")),
    ):
        return source, target
    return target, source


def relevant_relationships(
    labels: list[dict[str, Any]], evidence: list[dict[str, Any]]
) -> dict[str, dict[str, str]]:
    """Apply independent relevance rules to evidence; labels never enter operational code."""
    relevant: dict[str, dict[str, str]] = {}
    spans_by_id: dict[tuple[str, str], dict[str, Any]] = {}
    for item in evidence:
        if item.get("event_type") != "trace_span":
            continue
        trace_id = item.get("trace_id")
        span_id = item.get("span_id")
        if isinstance(trace_id, str) and trace_id:
            if isinstance(span_id, str) and span_id:
                spans_by_id[(trace_id, span_id)] = item

    for label in labels:
        rule = label.get("rule")
        kind = str(label.get("relationship_type", ""))
        name = str(label.get("name", rule))
        if rule == "direct_parent_child":
            for target in evidence:
                if target.get("event_type") != "trace_span":
                    continue
                trace_id = target.get("trace_id")
                parent_id = target.get("parent_span_id")
                if not isinstance(trace_id, str) or not isinstance(parent_id, str):
                    continue
                source = spans_by_id.get((trace_id, parent_id))
                if source is None:
                    continue
                if source.get("service_name") != label.get("source_service"):
                    continue
                if target.get("service_name") != label.get("target_service"):
                    continue
                minimum_status = label.get("minimum_status_code")
                if minimum_status is not None and _int_attribute(
                    target, "http.response.status_code", "http.status_code"
                ) < int(minimum_status):
                    continue
                key = relationship_key(
                    kind, str(source.get("event_id", "")), str(target.get("event_id", ""))
                )
                relevant[key] = {"name": name, "relationship_type": kind}
        elif rule == "anomaly_to_symptom":
            anomalies = [
                item
                for item in evidence
                if item.get("event_type") == "metric_anomaly"
                and item.get("service_name") == label.get("anomaly_service")
                and item.get("attributes", {}).get("metric.name") == label.get("anomaly_metric")
            ]
            symptoms = [
                item
                for item in evidence
                if item.get("event_type") == label.get("symptom_event_type")
                and item.get("service_name") == label.get("symptom_service")
            ]
            window_seconds = float(label.get("window_seconds", 120))
            for anomaly in anomalies:
                anomaly_time = _timestamp(anomaly.get("timestamp"))
                for symptom in symptoms:
                    symptom_time = _timestamp(symptom.get("timestamp"))
                    if anomaly_time is None or symptom_time is None:
                        continue
                    if abs((symptom_time - anomaly_time).total_seconds()) > window_seconds:
                        continue
                    if anomaly.get("trace_id") and anomaly.get("trace_id") == symptom.get(
                        "trace_id"
                    ):
                        continue
                    minimum_duration = label.get("minimum_duration_ms")
                    minimum_status = label.get("minimum_status_code")
                    if minimum_duration is not None and _float_attribute(
                        symptom, "duration_ms"
                    ) < float(minimum_duration):
                        continue
                    if minimum_status is not None and _int_attribute(
                        symptom, "http.response.status_code", "http.status_code"
                    ) < int(minimum_status):
                        continue
                    source, target = _ordered_pair(anomaly, symptom)
                    key = relationship_key(
                        kind, str(source.get("event_id", "")), str(target.get("event_id", ""))
                    )
                    relevant[key] = {"name": name, "relationship_type": kind}
        elif rule in {"deployment_to_failure", "deployment_to_metric"}:
            deployments = [
                item
                for item in evidence
                if item.get("event_type") == "deployment"
                and item.get("service_name") == label.get("deployment_service")
            ]
            observations = [
                item
                for item in evidence
                if item.get("event_type") == label.get("target_event_type")
                and item.get("service_name") == label.get("target_service")
            ]
            window_seconds = float(label.get("window_seconds", 1800))
            for deployment in deployments:
                deployment_time = _timestamp(deployment.get("timestamp"))
                for observation in observations:
                    observed_at = _timestamp(observation.get("timestamp"))
                    if deployment_time is None or observed_at is None:
                        continue
                    elapsed = (observed_at - deployment_time).total_seconds()
                    if elapsed < 0 or elapsed > window_seconds:
                        continue
                    target_metric = label.get("target_metric")
                    if (
                        target_metric
                        and observation.get("attributes", {}).get("metric.name") != target_metric
                    ):
                        continue
                    minimum_status = label.get("minimum_status_code")
                    if minimum_status is not None and _int_attribute(
                        observation, "http.response.status_code", "http.status_code"
                    ) < int(minimum_status):
                        continue
                    key = relationship_key(
                        kind,
                        str(deployment.get("event_id", "")),
                        str(observation.get("event_id", "")),
                    )
                    relevant[key] = {"name": name, "relationship_type": kind}

    return relevant


def ranking_metrics(
    ranked_keys: list[str], relevant_keys: set[str], k: int
) -> dict[str, float | int | None]:
    if k < 1:
        raise ValueError("k must be positive")
    top = ranked_keys[:k]
    relevant_ranks = [index for index, key in enumerate(top, start=1) if key in relevant_keys]
    precision = len(relevant_ranks) / k
    recall = len(relevant_ranks) / len(relevant_keys) if relevant_keys else None
    reciprocal_rank = 1.0 / relevant_ranks[0] if relevant_ranks else 0.0
    dcg = sum(1.0 / log2(rank + 1) for rank in relevant_ranks)
    ideal_length = min(k, len(relevant_keys))
    ideal_dcg = sum(1.0 / log2(rank + 1) for rank in range(1, ideal_length + 1))
    ndcg = dcg / ideal_dcg if ideal_dcg else None
    return {
        "precision_at_k": precision,
        "recall_at_k": recall,
        "mean_reciprocal_rank": reciprocal_rank,
        "ndcg_at_k": ndcg,
        "relevant_retrieved_at_k": len(relevant_ranks),
        "known_relevant_relationships": len(relevant_keys),
    }
