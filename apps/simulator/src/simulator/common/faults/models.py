from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, model_validator

FaultKind = Literal[
    "payment_latency", "deployment_regression", "checkout_db_pool_exhaustion"
]


class FaultActivation(BaseModel):
    kind: FaultKind
    duration_seconds: int = Field(default=60, ge=1, le=300)
    latency_ms: int = Field(default=1_500, ge=1, le=10_000)

    @model_validator(mode="after")
    def latency_only_for_latency_fault(self) -> "FaultActivation":
        if self.kind != "payment_latency" and self.latency_ms != 1_500:
            raise ValueError("latency_ms is only configurable for payment_latency")
        return self


class ActiveFault(BaseModel):
    kind: FaultKind
    duration_seconds: int
    latency_ms: int | None
    activated_at: datetime
    expires_at: datetime


def make_active_fault(activation: FaultActivation) -> ActiveFault:
    now = datetime.now(UTC)
    return ActiveFault(
        kind=activation.kind,
        duration_seconds=activation.duration_seconds,
        latency_ms=activation.latency_ms if activation.kind == "payment_latency" else None,
        activated_at=now,
        expires_at=now + timedelta(seconds=activation.duration_seconds),
    )
