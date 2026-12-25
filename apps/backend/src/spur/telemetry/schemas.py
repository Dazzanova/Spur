from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EventType = Literal["log", "trace_span", "deployment", "metric_anomaly"]
EvidenceSource = Literal["loki", "tempo", "prometheus", "deployment_store"]
EventClassification = Literal["observed", "calculated"]


class UTCModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="after")
    @classmethod
    def normalize_datetime_fields(cls, value: Any) -> Any:
        if isinstance(value, datetime):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("timestamps must include a timezone")
            return value.astimezone(UTC)
        return value


class NormalizedEvent(UTCModel):
    event_id: str
    event_type: EventType
    timestamp: datetime
    ingested_at: datetime
    service_name: str | None = None
    environment: str | None = None
    severity: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
    parent_span_id: str | None = None
    source: EvidenceSource
    classification: EventClassification = "observed"
    message: str | None = None
    resource_attributes: dict[str, Any] = Field(default_factory=dict)
    attributes: dict[str, Any] = Field(default_factory=dict)
    source_reference: dict[str, Any] = Field(default_factory=dict)


class MetricObservation(UTCModel):
    metric_name: str
    timestamp: datetime
    value: float
    service_name: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    unit: str | None = None
    source_reference: dict[str, Any] = Field(default_factory=dict)


class MetricSeries(UTCModel):
    metric_name: str
    service_name: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    unit: str | None = None
    observations: list[MetricObservation]
    source_reference: dict[str, Any] = Field(default_factory=dict)


class MetricAnomaly(UTCModel):
    metric_name: str
    service_name: str | None = None
    timestamp: datetime
    baseline_mean: float
    current_mean: float
    current_peak: float | None = None
    threshold_observation_count: int = 0
    relative_change: float | None
    z_score: float | None
    severity: Literal["warning", "critical"]
    explanation: str
    labels: dict[str, str] = Field(default_factory=dict)
    source_reference: dict[str, Any] = Field(default_factory=dict)
    baseline_median: float | None = None
    current_median: float | None = None
    baseline_mad: float | None = None
    baseline_sample_count: int = 0
    current_sample_count: int = 0
    baseline_window_start: datetime | None = None
    baseline_window_end: datetime | None = None
    current_window_start: datetime | None = None
    current_window_end: datetime | None = None
    detection_method: str = ""
    confidence: Literal["low", "moderate", "high"] = "moderate"


class TraceSpan(UTCModel):
    trace_id: str
    span_id: str
    parent_span_id: str | None = None
    service_name: str | None = None
    environment: str | None = None
    name: str
    kind: str | None = None
    started_at: datetime
    ended_at: datetime
    duration_ms: float = Field(ge=0)
    status: str = "unset"
    http_status_code: int | None = None
    resource_attributes: dict[str, Any] = Field(default_factory=dict)
    attributes: dict[str, Any] = Field(default_factory=dict)
    source_reference: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_span_time(self) -> "TraceSpan":
        if self.ended_at < self.started_at:
            raise ValueError("span end must not precede span start")
        return self


class DeploymentEvent(UTCModel):
    deployment_id: str
    service_name: str
    previous_version: str | None = None
    new_version: str
    environment: str
    timestamp: datetime
    source: str
    commit_sha: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    source_reference: dict[str, Any] = Field(default_factory=dict)


class EvidenceReference(BaseModel):
    source: EvidenceSource
    source_reference: dict[str, Any]
    event_id: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
