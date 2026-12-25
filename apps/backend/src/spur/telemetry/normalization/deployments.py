from datetime import UTC, datetime
from typing import Any

from spur.telemetry.normalization.common import stable_event_id
from spur.telemetry.schemas import DeploymentEvent, NormalizedEvent


def normalize_deployment_event(event: DeploymentEvent | dict[str, Any]) -> NormalizedEvent:
    payload = event.model_dump(mode="json") if isinstance(event, DeploymentEvent) else event
    timestamp = payload.get("timestamp") or payload.get("occurred_at")
    if isinstance(timestamp, str):
        timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if not isinstance(timestamp, datetime):
        raise ValueError("deployment event is missing a valid timestamp")
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    timestamp = timestamp.astimezone(UTC)
    deployment_id = str(payload["deployment_id"])
    attributes = {
        "deployment.id": deployment_id,
        "deployment.previous_version": payload.get("previous_version"),
        "deployment.new_version": payload["new_version"],
        "deployment.commit_sha": payload.get("commit_sha"),
        **payload.get("attributes", {}),
    }
    return NormalizedEvent(
        event_id=stable_event_id("deployment_store", "deployment", deployment_id),
        event_type="deployment",
        timestamp=timestamp,
        ingested_at=datetime.now(UTC),
        service_name=str(payload["service_name"]),
        environment=str(payload["environment"]),
        source="deployment_store",
        message=f"{payload['service_name']} deployed version {payload['new_version']}",
        attributes=attributes,
        source_reference={
            "backend": payload.get("source", "deployment_store"),
            "deployment_id": deployment_id,
            "commit_sha": payload.get("commit_sha"),
        },
    )
