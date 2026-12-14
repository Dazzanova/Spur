import asyncio

from fastapi import HTTPException

from simulator.common.faults.models import ActiveFault


async def apply_payment_policy(fault: ActiveFault | None) -> None:
    if fault is None:
        return
    if fault.kind == "payment_latency" and fault.latency_ms is not None:
        await asyncio.sleep(fault.latency_ms / 1_000)
    elif fault.kind == "deployment_regression":
        raise HTTPException(
            status_code=503, detail="Payment authorization is temporarily unavailable"
        )
