import re
from datetime import datetime, timedelta

from spur.core.config import Settings
from spur.telemetry.collectors.common import (
    ConnectorError,
    request_json,
    timeout_client,
    validate_window,
)
from spur.telemetry.normalization.logs import normalize_loki_entry
from spur.telemetry.schemas import NormalizedEvent

_TRACE_ID = re.compile(r"^[0-9a-fA-F]{16,64}$")


class LokiConnector:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def query_logs(
        self,
        start: datetime,
        end: datetime,
        service_name: str | None = None,
        errors_only: bool = False,
        trace_id: str | None = None,
        limit: int | None = None,
    ) -> list[NormalizedEvent]:
        validate_window(
            start,
            end,
            timedelta(hours=self._settings.correlation_max_range_hours)
            + timedelta(minutes=self._settings.correlation_baseline_minutes),
        )
        if service_name and not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", service_name):
            raise ValueError("invalid service name")
        if trace_id and not _TRACE_ID.fullmatch(trace_id):
            raise ValueError("invalid trace ID")
        maximum = min(limit or self._settings.correlation_max_logs, 1_000)
        matchers = [f'service_name="{service_name}"'] if service_name else ['service_name=~".+"']
        if trace_id:
            matchers.append(f'trace_id="{trace_id.lower()}"')
        query = "{" + ",".join(matchers) + "}"
        if errors_only:
            query += ' |~ "(?i)(error|exception|timeout|failed)"'
        params = {
            "query": query,
            "start": str(int(start.timestamp() * 1_000_000_000)),
            "end": str(int(end.timestamp() * 1_000_000_000)),
            "limit": str(maximum),
            "direction": "backward",
        }
        async with timeout_client(
            self._settings.loki_url, self._settings.telemetry_query_timeout_seconds
        ) as client:
            payload = await request_json(client, "loki", "/loki/api/v1/query_range", params)
        data = payload.get("data")
        if not isinstance(data, dict):
            raise ConnectorError("loki", "missing query response data")

        events: list[NormalizedEvent] = []
        for stream in data.get("result", []):
            if not isinstance(stream, dict):
                continue
            labels = {str(key): str(value) for key, value in stream.get("stream", {}).items()}
            for entry in stream.get("values", []):
                if not isinstance(entry, list) or len(entry) < 2:
                    continue
                structured = entry[2] if len(entry) > 2 and isinstance(entry[2], list) else None
                events.append(
                    normalize_loki_entry(
                        labels,
                        entry[0],
                        str(entry[1]),
                        query,
                        start,
                        end,
                        structured,
                    )
                )
        return sorted(events, key=lambda event: event.timestamp)
