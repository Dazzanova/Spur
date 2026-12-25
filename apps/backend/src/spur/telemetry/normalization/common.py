import hashlib
import json
from datetime import UTC, datetime
from typing import Any


def stable_event_id(source: str, event_type: str, value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    digest = hashlib.sha256(f"{source}:{event_type}:{encoded}".encode()).hexdigest()[:40]
    return f"evt_{digest}"


def utc_from_unix_ns(timestamp_ns: str | int) -> datetime:
    return datetime.fromtimestamp(int(timestamp_ns) / 1_000_000_000, tz=UTC)


def utc_from_unix_seconds(timestamp: str | float | int) -> datetime:
    return datetime.fromtimestamp(float(timestamp), tz=UTC)


def parse_json_object(value: str) -> dict[str, Any] | None:
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None
