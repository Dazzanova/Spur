from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from spur.database.base import Base

if TYPE_CHECKING:
    from spur.models.evidence import CorrelationRun, EvidenceItem


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    environment: Mapped[str] = mapped_column(String(100), nullable=False, default="development")
    service_name: Mapped[str | None] = mapped_column(String(200), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    evidence: Mapped[list[EvidenceItem]] = relationship(
        back_populates="incident", cascade="all, delete-orphan"
    )
    runs: Mapped[list[CorrelationRun]] = relationship(
        back_populates="incident", cascade="all, delete-orphan"
    )
