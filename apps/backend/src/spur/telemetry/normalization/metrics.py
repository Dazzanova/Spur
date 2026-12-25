from datetime import UTC, datetime
from typing import Any

from spur.telemetry.normalization.common import stable_event_id, utc_from_unix_seconds
from spur.telemetry.schemas import MetricAnomaly, MetricObservation, MetricSeries, NormalizedEvent

JOB_TO_SERVICE = {
    "spur-api": "spur-api",
    "simulator-gateway": "simulator-gateway",
    "simulator-checkout": "simulator-checkout",
    "simulator-payment": "simulator-payment",
    "simulator-inventory": "simulator-inventory",
}


def normalize_prometheus_range(
    metric_name: str,
    result: dict[str, Any],
    query: str,
    start: datetime,
    end: datetime,
    unit: str | None = None,
) -> list[MetricSeries]:
    data = result.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("result"), list):
        return []
    output: list[MetricSeries] = []
    for item in data["result"]:
        if not isinstance(item, dict):
            continue
        raw_labels = item.get("metric", {})
        labels = (
            {str(key): str(value) for key, value in raw_labels.items()}
            if isinstance(raw_labels, dict)
            else {}
        )
        service = JOB_TO_SERVICE.get(labels.get("job", ""), labels.get("service_name"))
        raw_values = item.get("values") or []
        observations: list[MetricObservation] = []
        for pair in raw_values:
            if not isinstance(pair, list) or len(pair) != 2:
                continue
            try:
                value = float(pair[1])
                timestamp = utc_from_unix_seconds(pair[0])
            except (TypeError, ValueError, OverflowError):
                continue
            if not (value == value and abs(value) != float("inf")):
                continue
            observations.append(
                MetricObservation(
                    metric_name=metric_name,
                    timestamp=timestamp,
                    value=value,
                    service_name=service,
                    labels=labels,
                    unit=unit,
                    source_reference={"backend": "prometheus", "query": query},
                )
            )
        if observations:
            output.append(
                MetricSeries(
                    metric_name=metric_name,
                    service_name=service,
                    labels=labels,
                    unit=unit,
                    observations=observations,
                    source_reference={
                        "backend": "prometheus",
                        "query": query,
                        "time_range": {"start": start.isoformat(), "end": end.isoformat()},
                    },
                )
            )
    return output


def normalize_metric_anomaly(anomaly: MetricAnomaly) -> NormalizedEvent:
    event_values = {
        "metric": anomaly.metric_name,
        "service": anomaly.service_name,
        "timestamp": anomaly.timestamp.isoformat(),
        "labels": anomaly.labels,
    }
    return NormalizedEvent(
        event_id=stable_event_id("prometheus", "metric_anomaly", event_values),
        event_type="metric_anomaly",
        timestamp=anomaly.timestamp,
        ingested_at=datetime.now(UTC),
        service_name=anomaly.service_name,
        severity=anomaly.severity.upper(),
        source="prometheus",
        classification="calculated",
        message=anomaly.explanation,
        attributes={
            "metric.name": anomaly.metric_name,
            "baseline_mean": anomaly.baseline_mean,
            "current_mean": anomaly.current_mean,
            "current_peak": anomaly.current_peak,
            "threshold_observation_count": anomaly.threshold_observation_count,
            "relative_change": anomaly.relative_change,
            "z_score": anomaly.z_score,
            "baseline_median": anomaly.baseline_median,
            "current_median": anomaly.current_median,
            "baseline_mad": anomaly.baseline_mad,
            "baseline_sample_count": anomaly.baseline_sample_count,
            "current_sample_count": anomaly.current_sample_count,
            "baseline_window_start": anomaly.baseline_window_start.isoformat()
            if anomaly.baseline_window_start
            else None,
            "baseline_window_end": anomaly.baseline_window_end.isoformat()
            if anomaly.baseline_window_end
            else None,
            "current_window_start": anomaly.current_window_start.isoformat()
            if anomaly.current_window_start
            else None,
            "current_window_end": anomaly.current_window_end.isoformat()
            if anomaly.current_window_end
            else None,
            "detection_method": anomaly.detection_method,
            "confidence": anomaly.confidence,
            "severity": anomaly.severity,
            "labels": anomaly.labels,
        },
        source_reference=anomaly.source_reference,
    )
