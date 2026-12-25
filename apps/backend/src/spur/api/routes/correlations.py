import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from spur.core.config import get_settings
from spur.correlation.dependencies import (
    DependencyTopologyCache,
    aggregate_dependencies,
    dependencies_from_events,
)
from spur.correlation.graph import RELATIONSHIP_RANK_PRIORITY
from spur.database.session import get_session
from spur.incidents.schemas import (
    CorrelationResponse,
    CorrelationRunResponse,
    DependencyListResponse,
    EvidenceGraphResponse,
    EvidenceNodeReference,
    EvidenceResponse,
    GraphRelationshipResponse,
    TimelineResponse,
)
from spur.models import Correlation, CorrelationRun, EvidenceItem, Incident, TimelineEntry
from spur.telemetry.collectors.common import SUPPORTED_SERVICES
from spur.telemetry.collectors.tempo import TempoConnector
from spur.telemetry.normalization.traces import span_to_event
from spur.workers.celery_app import run_correlation_task

router = APIRouter(tags=["correlation"])
dependency_cache = DependencyTopologyCache()
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


async def _latest_run(
    session: AsyncSession, incident_id: uuid.UUID, run_id: uuid.UUID | None
) -> CorrelationRun | None:
    if run_id is not None:
        run = await session.get(CorrelationRun, run_id)
        if run is None or run.incident_id != incident_id:
            raise HTTPException(status_code=404, detail="Correlation run not found")
        return run
    return await session.scalar(
        select(CorrelationRun)
        .where(CorrelationRun.incident_id == incident_id)
        .order_by(CorrelationRun.created_at.desc())
        .limit(1)
    )


@router.post(
    "/api/v1/incidents/{incident_id}/correlate",
    response_model=CorrelationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_correlation(
    incident_id: uuid.UUID,
    session: SessionDependency,
) -> CorrelationRun:
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    settings = get_settings()
    maximum = timedelta(hours=settings.correlation_max_range_hours)
    if incident.ends_at - incident.starts_at > maximum:
        raise HTTPException(status_code=422, detail="Incident time range exceeds configured limit")
    run = CorrelationRun(incident_id=incident_id, status="queued")
    session.add(run)
    await session.commit()
    await session.refresh(run)
    try:
        run_correlation_task.delay(str(run.id))
    except Exception as exc:
        run.status = "failed"
        run.finished_at = datetime.now(UTC)
        run.connector_errors = {"queue": [str(exc)[:500]]}
        await session.commit()
        raise HTTPException(status_code=503, detail="Correlation worker is unavailable") from exc
    return run


@router.get(
    "/api/v1/incidents/{incident_id}/runs/{run_id}",
    response_model=CorrelationRunResponse,
)
async def get_correlation_run(
    incident_id: uuid.UUID,
    run_id: uuid.UUID,
    session: SessionDependency,
) -> CorrelationRun:
    run = await _latest_run(session, incident_id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Correlation run not found")
    return run


@router.get(
    "/api/v1/incidents/{incident_id}/evidence",
    response_model=list[EvidenceResponse],
)
async def list_incident_evidence(
    incident_id: uuid.UUID,
    session: SessionDependency,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> list[EvidenceItem]:
    if await session.get(Incident, incident_id) is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    rows = (
        (
            await session.execute(
                select(EvidenceItem)
                .where(EvidenceItem.incident_id == incident_id)
                .order_by(EvidenceItem.timestamp, EvidenceItem.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


@router.get(
    "/api/v1/incidents/{incident_id}/correlations",
    response_model=list[CorrelationResponse],
)
async def list_incident_correlations(
    incident_id: uuid.UUID,
    session: SessionDependency,
    run_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=1_000)] = 200,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> list[Correlation]:
    if await session.get(Incident, incident_id) is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    run = await _latest_run(session, incident_id, run_id)
    if run is None:
        return []
    rows = (
        (
            await session.execute(
                select(Correlation)
                .where(Correlation.incident_id == incident_id, Correlation.run_id == run.id)
                .order_by(Correlation.strength.desc(), Correlation.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


@router.get(
    "/api/v1/incidents/{incident_id}/graph",
    response_model=EvidenceGraphResponse,
)
async def get_incident_graph(
    incident_id: uuid.UUID,
    session: SessionDependency,
    run_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
    relationship_type: Annotated[str | None, Query(max_length=50)] = None,
    service_name: Annotated[str | None, Query(max_length=200)] = None,
    min_score: Annotated[float | None, Query(ge=0, le=1)] = None,
) -> EvidenceGraphResponse:
    if await session.get(Incident, incident_id) is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    run = await _latest_run(session, incident_id, run_id)
    if run is None:
        return EvidenceGraphResponse(
            incident_id=incident_id,
            run_id=None,
            items=[],
            metadata={
                "total_candidates": 0,
                "unique_candidates": 0,
                "deduplicated_candidates": 0,
                "threshold_removed": 0,
                "capacity_removed": 0,
                "retained_relationships": 0,
                "max_relationships": 0,
                "max_relationships_per_source": 0,
                "max_relationships_per_type": 0,
                "minimum_score": 0,
                "selection_strategy": "diverse_weighted_top_k",
                "candidate_generation_truncated": False,
                "truncated": False,
                "relationships_by_type": {},
            },
            total=0,
            limit=limit,
            offset=offset,
        )

    source = aliased(EvidenceItem)
    target = aliased(EvidenceItem)
    statement = (
        select(Correlation, source, target)
        .join(source, Correlation.source_evidence_id == source.id)
        .join(target, Correlation.target_evidence_id == target.id)
        .where(Correlation.incident_id == incident_id, Correlation.run_id == run.id)
    )
    count_statement = (
        select(func.count(Correlation.id))
        .select_from(Correlation)
        .join(source, Correlation.source_evidence_id == source.id)
        .join(target, Correlation.target_evidence_id == target.id)
        .where(Correlation.incident_id == incident_id, Correlation.run_id == run.id)
    )
    if relationship_type is not None:
        statement = statement.where(Correlation.relationship_type == relationship_type)
        count_statement = count_statement.where(Correlation.relationship_type == relationship_type)
    if service_name is not None:
        service_filter = or_(
            source.service_name == service_name, target.service_name == service_name
        )
        statement = statement.where(service_filter)
        count_statement = count_statement.where(service_filter)
    if min_score is not None:
        statement = statement.where(Correlation.strength >= min_score)
        count_statement = count_statement.where(Correlation.strength >= min_score)

    rows = (
        await session.execute(
            statement.order_by(
                Correlation.strength.desc(),
                case(
                    *(
                        (Correlation.relationship_type == relationship_type, priority)
                        for relationship_type, priority in RELATIONSHIP_RANK_PRIORITY.items()
                    ),
                    else_=len(RELATIONSHIP_RANK_PRIORITY),
                ),
                Correlation.relationship_type,
                Correlation.relationship_key,
            )
            .limit(limit)
            .offset(offset)
        )
    ).all()
    total = int(await session.scalar(count_statement) or 0)
    items: list[GraphRelationshipResponse] = []
    for relation, source_item, target_item in rows:
        body = CorrelationResponse.model_validate(relation).model_dump()
        body["source_evidence"] = EvidenceNodeReference.model_validate(source_item)
        body["target_evidence"] = EvidenceNodeReference.model_validate(target_item)
        items.append(GraphRelationshipResponse.model_validate(body))
    return EvidenceGraphResponse(
        incident_id=incident_id,
        run_id=run.id,
        items=items,
        metadata=run.graph_metadata,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/api/v1/incidents/{incident_id}/timeline",
    response_model=list[TimelineResponse],
)
async def get_incident_timeline(
    incident_id: uuid.UUID,
    session: SessionDependency,
    run_id: uuid.UUID | None = None,
) -> list[TimelineResponse]:
    if await session.get(Incident, incident_id) is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    run = await _latest_run(session, incident_id, run_id)
    if run is None:
        return []
    rows = (
        await session.execute(
            select(TimelineEntry, EvidenceItem)
            .join(EvidenceItem, TimelineEntry.evidence_id == EvidenceItem.id)
            .where(
                TimelineEntry.incident_id == incident_id,
                TimelineEntry.run_id == run.id,
            )
            .order_by(TimelineEntry.occurred_at, TimelineEntry.id)
        )
    ).all()
    return [
        TimelineResponse(
            occurred_at=entry.occurred_at,
            classification=entry.classification,
            evidence_type=entry.evidence_type,
            summary=entry.summary,
            evidence=EvidenceResponse.model_validate(evidence),
        )
        for entry, evidence in rows
    ]


@router.get("/api/v1/services/dependencies", response_model=DependencyListResponse)
async def get_service_dependencies(
    start: datetime | None = None,
    end: datetime | None = None,
    service_names: Annotated[list[str] | None, Query()] = None,
    refresh: bool = False,
) -> DependencyListResponse:
    settings = get_settings()
    actual_end = end or datetime.now(UTC)
    actual_start = start or actual_end - timedelta(hours=1)
    if actual_start.tzinfo is None or actual_end.tzinfo is None:
        raise HTTPException(status_code=422, detail="Timestamps must include a timezone")
    if actual_start >= actual_end:
        raise HTTPException(status_code=422, detail="start must precede end")
    if actual_end - actual_start > timedelta(hours=settings.correlation_max_range_hours):
        raise HTTPException(status_code=422, detail="Time range exceeds configured limit")
    if service_names and any(name not in SUPPORTED_SERVICES for name in service_names):
        raise HTTPException(status_code=422, detail="Unsupported service name")
    cache_key = "|".join(
        [
            actual_start.astimezone(UTC).isoformat(),
            actual_end.astimezone(UTC).isoformat(),
            ",".join(sorted(service_names or [])),
        ]
    )
    if not refresh:
        cached_edges = dependency_cache.get(cache_key)
        if cached_edges is not None:
            return DependencyListResponse(
                start=actual_start.astimezone(UTC),
                end=actual_end.astimezone(UTC),
                edges=cached_edges,
                warnings=[],
                cached=True,
            )
    batch = await TempoConnector(settings).collect(actual_start, actual_end, service_names)
    events = [span_to_event(span) for span in batch.records]
    edges = aggregate_dependencies(dependencies_from_events(events))
    dependency_cache.set(cache_key, edges)
    return DependencyListResponse(
        start=actual_start.astimezone(UTC),
        end=actual_end.astimezone(UTC),
        edges=edges,
        warnings=batch.warnings,
        cached=False,
    )
