from datetime import datetime

from spur.correlation.anomaly import MetricAnomalyDetector
from spur.telemetry.normalization.metrics import normalize_metric_anomaly
from spur.telemetry.schemas import MetricAnomaly, MetricSeries, NormalizedEvent


def detect_anomaly_events(
    detector: MetricAnomalyDetector,
    series: list[MetricSeries],
    incident_start: datetime,
    incident_end: datetime,
) -> tuple[list[MetricAnomaly], list[NormalizedEvent]]:
    anomalies = detector.detect(series, incident_start, incident_end)
    return anomalies, [normalize_metric_anomaly(anomaly) for anomaly in anomalies]
