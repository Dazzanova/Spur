from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from spur.core.config import get_settings
from spur.database.session import get_session
from spur.incidents.schemas import DeploymentEventCreate, DeploymentEventResponse
from spur.models import DeploymentEvent
from spur.telemetry.collectors.common import SUPPORTED_SERVICES

router = APIRouter(prefix="/api/v1/deployments", tags=["deployment evidence"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.post("", response_model=DeploymentEventResponse, status_code=status.HTTP_201_CREATED)
async def record_deployment(
    payload: DeploymentEventCreate,
    response: Response,
    session: SessionDependency,
) -> DeploymentEvent:
    settings = get_settings()
    if not settings.fault_injection_enabled or settings.environment.lower() not in {
        "development",
        "test",
    }:
        raise HTTPException(status_code=404, detail="Not found")
    if payload.service_name not in SUPPORTED_SERVICES:
        raise HTTPException(status_code=422, detail="Unsupported service name")

    def matches_payload(existing: DeploymentEvent) -> bool:
        return (
            existing.service_name == payload.service_name
            and existing.previous_version == payload.previous_version
            and existing.new_version == payload.new_version
            and existing.environment == payload.environment
            and existing.occurred_at == payload.occurred_at
            and existing.source == payload.source
            and existing.commit_sha == payload.commit_sha
            and existing.attributes == payload.attributes
        )

    existing = await session.scalar(
        select(DeploymentEvent).where(DeploymentEvent.deployment_id == payload.deployment_id)
    )
    if existing is not None:
        if not matches_payload(existing):
            raise HTTPException(status_code=409, detail="Deployment ID already exists")
        response.status_code = status.HTTP_200_OK
        return existing

    event = DeploymentEvent(
        deployment_id=payload.deployment_id,
        service_name=payload.service_name,
        previous_version=payload.previous_version,
        new_version=payload.new_version,
        environment=payload.environment,
        occurred_at=payload.occurred_at,
        source=payload.source,
        commit_sha=payload.commit_sha,
        attributes=payload.attributes,
        ingested_at=datetime.now(UTC),
    )
    session.add(event)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        existing = await session.scalar(
            select(DeploymentEvent).where(DeploymentEvent.deployment_id == payload.deployment_id)
        )
        if existing is not None and matches_payload(existing):
            response.status_code = status.HTTP_200_OK
            return existing
        raise HTTPException(status_code=409, detail="Could not record deployment event") from exc
    await session.refresh(event)
    response.status_code = status.HTTP_201_CREATED
    return event
