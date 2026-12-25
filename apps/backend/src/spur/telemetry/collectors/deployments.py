from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from spur.models.deployments import DeploymentEvent as DeploymentRow
from spur.telemetry.normalization.deployments import normalize_deployment_event
from spur.telemetry.schemas import NormalizedEvent


async def collect_deployment_events(
    session: AsyncSession,
    start: datetime,
    end: datetime,
    service_names: list[str] | None = None,
    environment: str | None = None,
    limit: int = 500,
) -> list[NormalizedEvent]:
    statement = select(DeploymentRow).where(
        DeploymentRow.occurred_at >= start,
        DeploymentRow.occurred_at <= end,
    )
    if service_names:
        statement = statement.where(DeploymentRow.service_name.in_(service_names))
    if environment:
        statement = statement.where(DeploymentRow.environment == environment)
    rows = (
        (await session.execute(statement.order_by(DeploymentRow.occurred_at).limit(limit)))
        .scalars()
        .all()
    )
    events: list[NormalizedEvent] = []
    for row in rows:
        events.append(
            normalize_deployment_event(
                {
                    "deployment_id": row.deployment_id,
                    "service_name": row.service_name,
                    "previous_version": row.previous_version,
                    "new_version": row.new_version,
                    "environment": row.environment,
                    "timestamp": row.occurred_at,
                    "source": row.source,
                    "commit_sha": row.commit_sha,
                    "attributes": row.attributes,
                }
            )
        )
    return events
