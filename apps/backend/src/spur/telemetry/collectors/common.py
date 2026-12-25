import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx

QueryValue = str | int | float | bool | None

SUPPORTED_SERVICES = {
    "spur-api",
    "simulator-gateway",
    "simulator-checkout",
    "simulator-payment",
    "simulator-inventory",
}


class ConnectorError(RuntimeError):
    def __init__(self, backend: str, detail: str) -> None:
        super().__init__(f"{backend}: {detail}")
        self.backend = backend
        self.detail = detail


@dataclass
class CollectorBatch[T]:
    records: list[T]
    warnings: list[str]


def validate_window(start: datetime, end: datetime, max_range: timedelta) -> None:
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("time range timestamps must be timezone-aware")
    if start >= end:
        raise ValueError("time range start must precede end")
    if end - start > max_range:
        raise ValueError(f"time range exceeds the configured {max_range} limit")


def service_job(service_name: str) -> str:
    if service_name not in SUPPORTED_SERVICES:
        raise ValueError("unsupported service name")
    return service_name


async def request_json(
    client: httpx.AsyncClient,
    backend: str,
    path: str,
    params: Mapping[str, QueryValue | Sequence[QueryValue]],
) -> dict[str, object]:
    payload: object | None = None
    for attempt in range(2):
        try:
            response = await client.get(path, params=params)
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 0:
                    await asyncio.sleep(0.1)
                    continue
            response.raise_for_status()
            payload = response.json()
            break
        except httpx.HTTPStatusError as exc:
            if attempt == 0 and exc.response.status_code >= 500:
                await asyncio.sleep(0.1)
                continue
            raise ConnectorError(backend, f"request failed at {path}: {exc}") from exc
        except (httpx.RequestError, ValueError) as exc:
            if attempt == 0:
                await asyncio.sleep(0.1)
                continue
            raise ConnectorError(backend, f"request failed at {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ConnectorError(backend, f"invalid JSON response at {path}")
    if payload.get("status") == "error":
        raise ConnectorError(backend, str(payload.get("error", "query failed")))
    return payload


def timeout_client(base_url: str, timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=base_url.rstrip("/"),
        timeout=httpx.Timeout(timeout, connect=min(timeout, 2.0)),
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
    )
