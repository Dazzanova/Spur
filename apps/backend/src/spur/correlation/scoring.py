from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from math import isfinite

from spur.telemetry.schemas import NormalizedEvent

DEFAULT_WEIGHTS = {
    "temporal": 0.18,
    "trace": 0.32,
    "dependency": 0.18,
    "anomaly": 0.14,
    "deployment": 0.08,
    "evidence_quality": 0.05,
    "source_reliability": 0.05,
    "relationship_context": 0.12,
}

RELATIONSHIP_CONTEXT_SCORES = {
    "service_dependency": 1.0,
    "deployment_association": 1.0,
    "temporal_relation": 0.85,
    "anomaly_cooccurrence": 0.6,
    "parent_child_span": 0.4,
    "same_trace": 0.3,
}

RELATIONSHIP_COMPONENTS = {
    "parent_child_span": (
        "trace",
        "anomaly",
        "relationship_context",
        "evidence_quality",
        "source_reliability",
    ),
    "service_dependency": (
        "trace",
        "dependency",
        "anomaly",
        "relationship_context",
        "evidence_quality",
        "source_reliability",
    ),
    "same_trace": (
        "trace",
        "anomaly",
        "relationship_context",
        "evidence_quality",
        "source_reliability",
    ),
    "temporal_relation": (
        "temporal",
        "anomaly",
        "relationship_context",
        "evidence_quality",
        "source_reliability",
    ),
    "anomaly_cooccurrence": (
        "temporal",
        "anomaly",
        "relationship_context",
        "evidence_quality",
        "source_reliability",
    ),
    "deployment_association": (
        "temporal",
        "deployment",
        "anomaly",
        "relationship_context",
        "evidence_quality",
        "source_reliability",
    ),
}


@dataclass(frozen=True)
class ScoredRelationship:
    source_event_id: str
    target_event_id: str
    relationship_type: str
    method: str
    strength: float
    component_scores: dict[str, float] = field(default_factory=dict)
    explanation: str = ""

    @property
    def relationship_key(self) -> str:
        """Stable key for the directed evidence pair and relationship interpretation."""
        source, target = self.source_event_id, self.target_event_id
        if self.relationship_type == "anomaly_cooccurrence" and target < source:
            source, target = target, source
        value = f"{self.relationship_type}\0{source}\0{target}"
        return sha256(value.encode("utf-8")).hexdigest()


class CorrelationScorer:
    """Weighted evidence relevance score; it is not a probability of causation."""

    def __init__(self, weights: dict[str, float] | None = None) -> None:
        self.weights = weights.copy() if weights is not None else DEFAULT_WEIGHTS.copy()
        if (
            not self.weights
            or any(not isfinite(value) or value < 0 for value in self.weights.values())
            or sum(self.weights.values()) <= 0
        ):
            raise ValueError("correlation weights must be finite, non-negative, and non-zero")

    def score(self, components: dict[str, float], relationship_type: str | None = None) -> float:
        if relationship_type is None:
            dimensions = tuple(key for key in components if key in self.weights)
        else:
            dimensions = RELATIONSHIP_COMPONENTS.get(
                relationship_type, tuple(key for key in components if key in self.weights)
            )
            # Dependency is a conditional signal for deployment edges to a trace-related caller.
            if "dependency" in components and "dependency" not in dimensions:
                dimensions = (*dimensions, "dependency")
        denominator = sum(self.weights.get(key, 0.0) for key in dimensions)
        if denominator <= 0:
            return 0.0
        weighted = sum(
            self.weights.get(key, 0.0) * min(max(components.get(key, 0.0), 0.0), 1.0)
            for key in dimensions
        )
        return round(weighted / denominator, 4)

    @staticmethod
    def relationship_context_component(relationship_type: str) -> float:
        return RELATIONSHIP_CONTEXT_SCORES.get(relationship_type, 0.5)

    @staticmethod
    def temporal_component(delta_seconds: float, window_seconds: float) -> float:
        if window_seconds <= 0 or delta_seconds < 0 or delta_seconds > window_seconds:
            return 0.0
        return round(max(0.0, 1.0 - delta_seconds / window_seconds), 4)

    @staticmethod
    def anomaly_component(event: NormalizedEvent) -> float | None:
        attributes = event.attributes
        if event.event_type == "metric_anomaly":
            relative = attributes.get("relative_change")
            z_score = attributes.get("z_score")
            relative_score = min(abs(float(relative)) / 2.0, 1.0) if relative is not None else 0.0
            z_score_value = min(abs(float(z_score)) / 5.0, 1.0) if z_score is not None else 0.0
            pool_value = (
                min(
                    max(
                        float(attributes.get("current_mean", 0.0)),
                        float(attributes.get("current_peak", 0.0) or 0.0),
                    ),
                    1.0,
                )
                if attributes.get("metric.name")
                in {"database_pool_utilization", "simulator_database_pool_utilization"}
                else 0.0
            )
            return max(relative_score, z_score_value, pool_value)
        if event.event_type == "trace_span":
            try:
                status = int(
                    attributes.get(
                        "http.response.status_code", attributes.get("http.status_code", 0)
                    )
                )
                duration_ms = max(0.0, float(attributes.get("duration_ms", 0.0)))
            except (TypeError, ValueError):
                return 0.0
            if status >= 500:
                return 1.0
            return min(duration_ms / 500.0, 1.0) if duration_ms >= 250 else 0.0
        if event.event_type == "log":
            severity = str(event.severity or "").upper()
            if severity in {"ERROR", "CRITICAL"}:
                return 1.0
            if severity in {"WARN", "WARNING"}:
                return 0.5
        return None

    @staticmethod
    def evidence_quality(source: NormalizedEvent, target: NormalizedEvent) -> float:
        quality = {"observed": 1.0, "calculated": 0.9}
        values = [quality.get(source.classification, 0.6), quality.get(target.classification, 0.6)]
        return min(values)

    @staticmethod
    def source_reliability(source: NormalizedEvent, target: NormalizedEvent) -> float:
        reliability = {
            "tempo": 1.0,
            "prometheus": 0.98,
            "loki": 0.94,
            "deployment_store": 0.92,
            "simulator": 0.92,
        }
        return min(
            reliability.get(source.source, 0.75),
            reliability.get(target.source, 0.75),
        )

    @classmethod
    def quality_components(
        cls, source: NormalizedEvent, target: NormalizedEvent
    ) -> dict[str, float]:
        return {
            "evidence_quality": cls.evidence_quality(source, target),
            "source_reliability": cls.source_reliability(source, target),
        }
