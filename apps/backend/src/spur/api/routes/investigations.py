from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from spur.core.config import get_settings
from spur.database.session import get_session
from spur.investigation import (
    ContextEvidence,
    ContextRelationship,
    InvestigationContext,
    InvestigationProviderError,
    InvestigationSummary,
    InvestigationTimeoutError,
    generate_investigation_summary,
)
from spur.models import Correlation, CorrelationRun, EvidenceItem, Incident, TimelineEntry

router = APIRouter(tags=["investigations"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


class InvestigationSummaryRequest(BaseModel):
    run_id: uuid.UUID


def _context_evidence(
    evidence: EvidenceItem,
    occurred_at: datetime,
    summary: str | None = None,
) -> ContextEvidence:
    evidence_summary = (
        summary or evidence.message or f"{evidence.event_type} from {evidence.source}"
    )
    return ContextEvidence(
        id=evidence.id,
        occurred_at=occurred_at,
        event_type=evidence.event_type,
        source=evidence.source,
        service_name=evidence.service_name,
        classification=evidence.classification,
        severity=evidence.severity,
        summary=evidence_summary[:500],
        message=evidence.message[:500] if evidence.message else None,
    )


@router.post(
    "/api/v1/incidents/{incident_id}/investigation-summary",
    response_model=InvestigationSummary,
)
async def create_investigation_summary(
    incident_id: uuid.UUID,
    payload: InvestigationSummaryRequest,
    session: SessionDependency,
) -> InvestigationSummary:
    settings = get_settings()
    if (
        not settings.ai_investigation_enabled
        or settings.environment.lower() not in {"development", "test"}
    ):
        raise HTTPException(status_code=404, detail="AI investigation is disabled")
    if not settings.openai_api_key or not settings.openai_api_key.get_secret_value().strip():
        raise HTTPException(status_code=503, detail="OpenAI is not configured")

    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    run = await session.get(CorrelationRun, payload.run_id)
    if run is None or run.incident_id != incident_id:
        raise HTTPException(status_code=404, detail="Correlation run not found")
    if run.status not in {"completed", "partial"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A completed or partial correlation run is required",
        )

    timeline_rows = (
        await session.execute(
            select(TimelineEntry, EvidenceItem)
            .join(EvidenceItem, TimelineEntry.evidence_id == EvidenceItem.id)
            .where(TimelineEntry.incident_id == incident_id, TimelineEntry.run_id == run.id)
            .order_by(TimelineEntry.occurred_at, TimelineEntry.id)
            .limit(40)
        )
    ).all()
    if not timeline_rows:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This correlation run has no evidence to summarize",
        )

    source = aliased(EvidenceItem)
    target = aliased(EvidenceItem)
    relationship_rows = (
        await session.execute(
            select(Correlation, source, target)
            .join(source, Correlation.source_evidence_id == source.id)
            .join(target, Correlation.target_evidence_id == target.id)
            .where(Correlation.incident_id == incident_id, Correlation.run_id == run.id)
            .order_by(Correlation.strength.desc(), Correlation.relationship_type)
            .limit(30)
        )
    ).all()

    evidence_by_id: dict[uuid.UUID, ContextEvidence] = {}
    timeline_ids: list[uuid.UUID] = []
    for entry, evidence in timeline_rows:
        timeline_ids.append(evidence.id)
        evidence_by_id.setdefault(
            evidence.id, _context_evidence(evidence, entry.occurred_at, entry.summary)
        )

    relationships: list[ContextRelationship] = []
    for relation, source_evidence, target_evidence in relationship_rows:
        evidence_by_id.setdefault(
            source_evidence.id,
            _context_evidence(source_evidence, source_evidence.timestamp),
        )
        evidence_by_id.setdefault(
            target_evidence.id,
            _context_evidence(target_evidence, target_evidence.timestamp),
        )
        relationships.append(
            ContextRelationship(
                source_evidence_id=source_evidence.id,
                target_evidence_id=target_evidence.id,
                relationship_type=relation.relationship_type,
                strength=relation.strength,
                explanation=relation.explanation[:500],
            )
        )

    context = InvestigationContext(
        incident_title=incident.title,
        environment=incident.environment,
        service_name=incident.service_name,
        starts_at=incident.starts_at,
        ends_at=incident.ends_at,
        timeline=timeline_ids,
        evidence=list(evidence_by_id.values()),
        relationships=relationships,
    )
    try:
        return await generate_investigation_summary(context, run.id, settings)
    except InvestigationTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except InvestigationProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
