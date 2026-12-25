import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return value.astimezone(UTC)


class IncidentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)
    environment: str = Field(default="development", min_length=1, max_length=100)
    service_name: str | None = Field(default=None, max_length=200)
    starts_at: datetime
    ends_at: datetime

    _utc_starts = field_validator("starts_at", mode="after")(as_utc)
    _utc_ends = field_validator("ends_at", mode="after")(as_utc)

    @model_validator(mode="after")
    def validate_time_range(self) -> "IncidentCreate":
        if self.starts_at >= self.ends_at:
            raise ValueError("starts_at must be earlier than ends_at")
        return self


class IncidentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    description: str | None
    environment: str
    service_name: str | None
    starts_at: datetime
    ends_at: datetime
    created_at: datetime


class IncidentListResponse(BaseModel):
    items: list[IncidentResponse]
    limit: int
    offset: int


class EvidenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_id: str
    event_type: str
    source: str
    timestamp: datetime
    ingested_at: datetime
    service_name: str | None
    environment: str | None
    severity: str | None
    trace_id: str | None
    span_id: str | None
    parent_span_id: str | None
    classification: str
    message: str | None
    resource_attributes: dict[str, Any]
    attributes: dict[str, Any]
    source_reference: dict[str, Any]


class CorrelationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    relationship_key: str
    source_evidence_id: uuid.UUID
    target_evidence_id: uuid.UUID
    relationship_type: str
    method: str
    strength: float = Field(ge=0, le=1)
    score_interpretation: str = "evidence relevance, not probability of causation"
    component_scores: dict[str, Any]
    explanation: str
    window_start: datetime | None
    window_end: datetime | None


class EvidenceNodeReference(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_id: str
    event_type: str
    source: str
    service_name: str | None
    timestamp: datetime
    classification: str
    severity: str | None
    message: str | None
    trace_id: str | None
    span_id: str | None
    attributes: dict[str, Any]
    source_reference: dict[str, Any]


class GraphRelationshipResponse(CorrelationResponse):
    source_evidence: EvidenceNodeReference
    target_evidence: EvidenceNodeReference


class EvidenceGraphResponse(BaseModel):
    incident_id: uuid.UUID
    run_id: uuid.UUID | None
    items: list[GraphRelationshipResponse]
    metadata: dict[str, Any]
    total: int
    limit: int
    offset: int


class TimelineResponse(BaseModel):
    occurred_at: datetime
    classification: str
    evidence_type: str
    summary: str
    evidence: EvidenceResponse


class DependencyEdgeResponse(BaseModel):
    source_service: str
    target_service: str
    request_count: int
    failed_request_count: int
    mean_duration_ms: float | None
    last_seen_at: datetime
    evidence_ids: list[str]


class DependencyListResponse(BaseModel):
    start: datetime
    end: datetime
    edges: list[DependencyEdgeResponse]
    warnings: list[str]
    cached: bool = False


class CorrelationRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    status: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    connector_errors: dict[str, Any]
    graph_metadata: dict[str, Any] = Field(default_factory=dict)
    evidence_count: int
    relationship_count: int
    anomaly_count: int


class DeploymentEventCreate(BaseModel):
    deployment_id: str = Field(min_length=1, max_length=200)
    service_name: str = Field(min_length=1, max_length=200)
    previous_version: str | None = Field(default=None, max_length=100)
    new_version: str = Field(min_length=1, max_length=100)
    environment: str = Field(default="development", min_length=1, max_length=100)
    occurred_at: datetime
    source: str = Field(default="manual", min_length=1, max_length=100)
    commit_sha: str | None = Field(default=None, max_length=64)
    attributes: dict[str, Any] = Field(default_factory=dict)

    _utc_occurred = field_validator("occurred_at", mode="after")(as_utc)


class DeploymentEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    deployment_id: str
    service_name: str
    previous_version: str | None
    new_version: str
    environment: str
    occurred_at: datetime
    source: str
    commit_sha: str | None
    attributes: dict[str, Any]
    ingested_at: datetime
