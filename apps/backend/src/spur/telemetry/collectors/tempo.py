import asyncio
import re
from datetime import datetime, timedelta

from spur.core.config import Settings
from spur.telemetry.collectors.common import (
    SUPPORTED_SERVICES,
    CollectorBatch,
    request_json,
    timeout_client,
    validate_window,
)
from spur.telemetry.normalization.traces import normalize_tempo_trace
from spur.telemetry.schemas import TraceSpan

_TRACE_ID = re.compile(r"^[0-9a-fA-F]{16,64}$")


class TempoConnector:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def get_trace(self, trace_id: str, start: datetime, end: datetime) -> list[TraceSpan]:
        if not _TRACE_ID.fullmatch(trace_id):
            raise ValueError("invalid trace ID")
        validate_window(
            start,
            end,
            timedelta(hours=self._settings.correlation_max_range_hours),
        )
        async with timeout_client(
            self._settings.tempo_url, self._settings.telemetry_query_timeout_seconds
        ) as client:
            payload = await request_json(client, "tempo", f"/api/traces/{trace_id}", {})
        return normalize_tempo_trace(payload, trace_id.lower(), start, end)

    async def collect(
        self, start: datetime, end: datetime, services: list[str] | None = None
    ) -> CollectorBatch[TraceSpan]:
        validate_window(
            start,
            end,
            timedelta(hours=self._settings.correlation_max_range_hours),
        )
        selected = services or sorted(SUPPORTED_SERVICES)
        if any(service not in SUPPORTED_SERVICES for service in selected):
            raise ValueError("unsupported service name")
        warnings: list[str] = []
        trace_ids: dict[str, None] = {}
        async with timeout_client(
            self._settings.tempo_url, self._settings.telemetry_query_timeout_seconds
        ) as client:

            async def search(service: str) -> list[tuple[str, float, int]]:
                try:
                    payload = await request_json(
                        client,
                        "tempo",
                        "/api/search",
                        {
                            "start": int(start.timestamp()),
                            "end": int(end.timestamp()),
                            "limit": self._settings.correlation_max_traces,
                            "tags": f"service.name={service}",
                        },
                    )
                    traces = payload.get("traces", [])
                    if not isinstance(traces, list):
                        warnings.append(f"tempo: invalid search result for {service}")
                        return []
                    candidates: list[tuple[str, float, int]] = []
                    for item in traces:
                        if not isinstance(item, dict):
                            continue
                        trace_id = item.get("traceID")
                        if not isinstance(trace_id, str) or not _TRACE_ID.fullmatch(trace_id):
                            continue
                        try:
                            duration_ms = max(0.0, float(item.get("durationMs", 0)))
                            start_time_ns = int(item.get("startTimeUnixNano", 0))
                        except (TypeError, ValueError, OverflowError):
                            duration_ms = 0.0
                            start_time_ns = 0
                        candidates.append((trace_id.lower(), duration_ms, start_time_ns))
                    return candidates
                except Exception as exc:
                    warnings.append(f"tempo: search for {service} failed: {exc}")
                    return []

            search_results = await asyncio.gather(*(search(service) for service in selected))
            trace_candidates: dict[str, tuple[float, int]] = {}
            for result in search_results:
                for trace_id, duration_ms, start_time_ns in result:
                    current = trace_candidates.get(trace_id)
                    candidate_rank = (duration_ms, start_time_ns)
                    if current is None or candidate_rank > current:
                        trace_candidates[trace_id] = candidate_rank
            ranked_trace_ids = sorted(
                trace_candidates,
                key=lambda trace_id: (
                    -trace_candidates[trace_id][0],
                    -trace_candidates[trace_id][1],
                    trace_id,
                ),
            )
            trace_ids = dict.fromkeys(ranked_trace_ids[: self._settings.correlation_max_traces])

            semaphore = asyncio.Semaphore(10)

            async def fetch(trace_id: str) -> list[TraceSpan]:
                async with semaphore:
                    try:
                        payload = await request_json(client, "tempo", f"/api/traces/{trace_id}", {})
                        return normalize_tempo_trace(payload, trace_id, start, end)
                    except Exception as exc:
                        warnings.append(f"tempo: trace {trace_id} skipped: {exc}")
                        return []

            span_groups = await asyncio.gather(*(fetch(trace_id) for trace_id in trace_ids))
        spans = [span for group in span_groups for span in group]
        spans.sort(key=lambda span: (span.started_at, span.trace_id, span.span_id))
        return CollectorBatch(
            records=spans[: self._settings.correlation_max_spans], warnings=warnings
        )
