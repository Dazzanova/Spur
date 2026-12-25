import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from spur.core.config import get_settings
from spur.database.session import get_session
from spur.incidents.schemas import IncidentCreate, IncidentListResponse, IncidentResponse
from spur.models import Incident
from spur.telemetry.collectors.common import SUPPORTED_SERVICES

router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.post("", response_model=IncidentResponse, status_code=status.HTTP_201_CREATED)
async def create_incident(
    payload: IncidentCreate,
    session: SessionDependency,
) -> Incident:
    settings = get_settings()
    max_range = settings.correlation_max_range_hours * 3_600
    if (payload.ends_at - payload.starts_at).total_seconds() > max_range:
        raise HTTPException(status_code=422, detail="Incident time range exceeds configured limit")
    if payload.service_name is not None and payload.service_name not in SUPPORTED_SERVICES:
        raise HTTPException(status_code=422, detail="Unsupported service name")
    incident = Incident(**payload.model_dump())
    session.add(incident)
    await session.commit()
    await session.refresh(incident)
    return incident


@router.get("", response_model=IncidentListResponse)
async def list_incidents(
    session: SessionDependency,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> IncidentListResponse:
    rows = (
        (
            await session.execute(
                select(Incident).order_by(Incident.created_at.desc()).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return IncidentListResponse(
        items=[IncidentResponse.model_validate(row) for row in rows],
        limit=limit,
        offset=offset,
    )


@router.get("/{incident_id}", response_model=IncidentResponse)
async def get_incident(
    incident_id: uuid.UUID,
    session: SessionDependency,
) -> Incident:
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident
