from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from statistics import mean, median
from typing import Any

from spur.core.config import Settings
from spur.telemetry.schemas import MetricAnomaly, MetricObservation, MetricSeries


class MetricAnomalyDetector:
    """Deterministic, robust metric comparison with explicit data-quality outcomes."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def detect(
        self, series: list[MetricSeries], incident_start: datetime, incident_end: datetime
    ) -> list[MetricAnomaly]:
        anomalies, _ = self.analyze(series, incident_start, incident_end)
        return anomalies

    def analyze(
        self, series: list[MetricSeries], incident_start: datetime, incident_end: datetime
    ) -> tuple[list[MetricAnomaly], list[dict[str, Any]]]:
        if incident_start.tzinfo is None or incident_end.tzinfo is None:
            raise ValueError("incident window timestamps must include a timezone")
        incident_start = incident_start.astimezone(UTC)
        incident_end = incident_end.astimezone(UTC)
        if incident_start >= incident_end:
            raise ValueError("incident start must precede incident end")

        found: list[MetricAnomaly] = []
        diagnostics: list[dict[str, Any]] = []
        for item in series:
            groups: dict[tuple[tuple[str, str], ...], list[MetricObservation]] = defaultdict(list)
            for observation in item.observations:
                groups[tuple(sorted(observation.labels.items()))].append(observation)
            if not groups:
                diagnostics.append(self._diagnostic(item, "missing_metric_series", 0, 0))
                continue

            for label_pairs, observations in sorted(groups.items()):
                observations.sort(key=lambda point: (point.timestamp, point.value))
                latency = item.metric_name.startswith("latency_") or "duration" in item.metric_name
                clean = [
                    point
                    for point in observations
                    if point.timestamp <= incident_end
                    and (point.value > 0 or not latency)
                ]
                baseline_points = [point for point in clean if point.timestamp < incident_start]
                current_points = [
                    point for point in clean if incident_start <= point.timestamp <= incident_end
                ]
                status = self._sample_status(len(baseline_points), len(current_points))
                if status:
                    diagnostics.append(
                        self._diagnostic(
                            item,
                            status,
                            len(baseline_points),
                            len(current_points),
                            dict(label_pairs),
                        )
                    )
                    continue

                anomaly = self._evaluate(
                    item.metric_name,
                    item.service_name,
                    dict(label_pairs),
                    baseline_points,
                    current_points,
                    item.source_reference,
                )
                if anomaly is None:
                    diagnostics.append(
                        self._diagnostic(
                            item,
                            "no_anomaly_detected",
                            len(baseline_points),
                            len(current_points),
                            dict(label_pairs),
                        )
                    )
                else:
                    found.append(anomaly)
                    diagnostics.append(
                        self._diagnostic(
                            item,
                            "anomaly_detected",
                            len(baseline_points),
                            len(current_points),
                            dict(label_pairs),
                            severity=anomaly.severity,
                        )
                    )
        found.sort(key=lambda item: (item.timestamp, item.service_name or "", item.metric_name))
        diagnostics.sort(
            key=lambda item: (
                str(item.get("service_name", "")),
                str(item.get("metric_name", "")),
                str(item.get("labels", {})),
            )
        )
        return found, diagnostics

    def _sample_status(self, baseline_count: int, current_count: int) -> str | None:
        if baseline_count < self._settings.correlation_min_baseline_points:
            return "insufficient_baseline_samples"
        if current_count < self._settings.correlation_min_current_points:
            return "insufficient_current_samples"
        return None

    @staticmethod
    def _diagnostic(
        series: MetricSeries,
        status: str,
        baseline_count: int,
        current_count: int,
        labels: dict[str, str] | None = None,
        *,
        severity: str | None = None,
    ) -> dict[str, Any]:
        return {
            "metric_name": series.metric_name,
            "service_name": series.service_name,
            "status": status,
            "baseline_sample_count": baseline_count,
            "current_sample_count": current_count,
            "labels": labels or series.labels,
            "severity": severity,
            "source_reference": series.source_reference,
        }

    def _evaluate(
        self,
        metric_name: str,
        service_name: str | None,
        labels: dict[str, str],
        baseline_points: list[MetricObservation],
        current_points: list[MetricObservation],
        source_reference: dict[str, Any],
    ) -> MetricAnomaly | None:
        baseline = [point.value for point in baseline_points]
        current = [point.value for point in current_points]
        baseline_median = median(baseline)
        current_median = median(current)
        baseline_mean = mean(baseline)
        current_mean = mean(current)
        current_peak = max(current)
        mad = median([abs(value - baseline_median) for value in baseline])
        robust_sigma = 1.4826 * mad
        difference = current_median - baseline_median
        relative = difference / abs(baseline_median) if abs(baseline_median) > 1e-9 else None
        z_score = difference / robust_sigma if robust_sigma > 1e-9 else None
        threshold_count = sum(
            value >= self._settings.correlation_pool_utilization_threshold for value in current
        )

        if not self._is_anomaly(
            metric_name,
            baseline_median,
            current_median,
            current_peak,
            threshold_count,
            len(current),
            relative,
            z_score,
        ):
            return None

        critical_z = self._settings.correlation_critical_z_score_threshold
        critical = (z_score is not None and abs(z_score) >= critical_z) or self._absolute_critical(
            metric_name, current_peak
        )
        severity = "critical" if critical else "warning"
        current_window = [point.timestamp for point in current_points]
        baseline_window = [point.timestamp for point in baseline_points]
        direction = "increased" if difference >= 0 else "decreased"
        explanation = (
            f"{metric_name} for {service_name or 'an unlabelled service'} {direction}: "
            f"baseline median {baseline_median:.4g}, current median {current_median:.4g}, "
            f"using {len(baseline)} baseline and {len(current)} current samples "
            f"(median absolute deviation {mad:.4g})."
        )
        if metric_name in {
            "database_pool_utilization",
            "simulator_database_pool_utilization",
        }:
            explanation += (
                f" Pool utilization peak was {current_peak:.4g}; "
                f"{threshold_count}/{len(current)} samples met the configured "
                f"{self._settings.correlation_pool_utilization_threshold:.2f} threshold."
            )
        explanation += " This is an observed deviation, not a cause."
        return MetricAnomaly(
            metric_name=metric_name,
            service_name=service_name,
            timestamp=current_points[0].timestamp,
            baseline_mean=baseline_mean,
            current_mean=current_mean,
            current_peak=current_peak,
            threshold_observation_count=threshold_count,
            relative_change=relative,
            z_score=z_score,
            severity=severity,
            labels=labels,
            source_reference=source_reference,
            baseline_median=baseline_median,
            current_median=current_median,
            baseline_mad=mad,
            baseline_sample_count=len(baseline),
            current_sample_count=len(current),
            baseline_window_start=min(baseline_window),
            baseline_window_end=max(baseline_window),
            current_window_start=min(current_window),
            current_window_end=max(current_window),
            detection_method="median_mad_with_configured_relative_and_absolute_thresholds",
            confidence="high" if critical or len(current) >= 5 else "moderate",
            explanation=explanation,
        )

    def _absolute_critical(self, metric_name: str, current_peak: float) -> bool:
        return (
            metric_name in {"database_pool_utilization", "simulator_database_pool_utilization"}
            and current_peak >= self._settings.correlation_pool_utilization_threshold
        )

    def _is_anomaly(
        self,
        metric_name: str,
        baseline: float,
        current: float,
        current_peak: float,
        threshold_observation_count: int,
        current_observation_count: int,
        relative: float | None,
        z_score: float | None,
    ) -> bool:
        if metric_name in {"database_pool_utilization", "simulator_database_pool_utilization"}:
            threshold = self._settings.correlation_pool_utilization_threshold
            enough_threshold_samples = (
                current_observation_count > 0
                and threshold_observation_count / current_observation_count >= 0.5
            )
            return current_peak >= threshold and enough_threshold_samples and baseline < threshold
        if metric_name == "error_rate":
            delta = self._settings.correlation_error_rate_delta
            floor = self._settings.correlation_baseline_error_rate_floor
            return current - baseline >= delta or (baseline < floor and current >= delta)
        if metric_name == "request_rate":
            if baseline < 0.001:
                return current >= self._settings.correlation_min_request_rate
            ratio = current / baseline
            change_ratio = self._settings.correlation_request_rate_change_ratio
            return ratio >= change_ratio or ratio <= 1 / change_ratio

        minimum_delta = max(
            abs(baseline) * self._settings.correlation_relative_change_threshold,
            self._settings.correlation_min_latency_delta_seconds,
        )
        robust_threshold_passed = (
            z_score is None
            or abs(z_score) >= self._settings.correlation_z_score_threshold
        )
        relative_threshold_passed = (
            relative is not None
            and abs(relative) >= self._settings.correlation_relative_change_threshold
        )
        return current - baseline >= minimum_delta and (
            robust_threshold_passed or relative_threshold_passed
        )
