from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from spur.database.base import Base


class MetricAnomalyRecord(Base):
    __tablename__ = "metric_anomalies"
    __table_args__ = (
        Index("ix_metric_anomaly_incident_time", "incident_id", "occurred_at"),
        Index("ix_metric_anomaly_service_metric", "service_name", "metric_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("correlation_runs.id", ondelete="CASCADE"), nullable=False
    )
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence_items.id", ondelete="CASCADE"), nullable=False
    )
    metric_name: Mapped[str] = mapped_column(String(200), nullable=False)
    service_name: Mapped[str | None] = mapped_column(String(200))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    baseline_mean: Mapped[float] = mapped_column(Float, nullable=False)
    current_mean: Mapped[float] = mapped_column(Float, nullable=False)
    relative_change: Mapped[float | None] = mapped_column(Float)
    z_score: Mapped[float | None] = mapped_column(Float)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    labels: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    source_reference: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
