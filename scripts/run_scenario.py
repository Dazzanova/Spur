"""Run a controlled simulator fault and save observations, never evaluation labels."""

from __future__ import annotations

import argparse
import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]


def request_sample(
    client: httpx.Client, url: str, method: str, payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    started = time.perf_counter()
    response = client.request(method, url, json=payload)
    return {
        "observed_at": datetime.now(UTC).isoformat(),
        "status_code": response.status_code,
        "duration_ms": round((time.perf_counter() - started) * 1_000, 2),
    }


def sample_requests(
    client: httpx.Client,
    url: str,
    method: str,
    payload: dict[str, Any] | None,
    count: int,
    interval_seconds: float = 0,
) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    for index in range(count):
        if index and interval_seconds:
            time.sleep(interval_seconds)
        samples.append(request_sample(client, url, method, payload))
    return samples


def run(
    scenario: str,
    gateway_url: str,
    payment_url: str,
    backend_url: str,
    samples: int,
    sample_interval_seconds: float = 2.0,
    warmup_seconds: float = 0,
    checkout_url: str = "http://localhost:8081",
) -> dict[str, Any]:
    run_id = str(uuid.uuid4())
    started_at = datetime.now(UTC).isoformat()
    control_plane_pool = scenario == "database_pool_exhaustion"
    checkout_pool = scenario == "checkout_database_pool_exhaustion"
    target_url = backend_url if control_plane_pool else gateway_url
    control_url = (
        f"{backend_url}/admin/faults"
        if control_plane_pool
        else f"{checkout_url}/admin/faults"
        if checkout_pool
        else f"{payment_url}/admin/faults"
    )
    artifact: dict[str, Any] = {
        "run_id": run_id,
        "scenario": scenario,
        "started_at": started_at,
        "samples": samples,
        "sample_interval_seconds": sample_interval_seconds,
        "warmup_seconds": warmup_seconds,
        "warmup_request_count": 0,
        "warmup_started_at": None,
        "warmup_finished_at": None,
        "baseline": [],
        "during_fault": [],
        "recovery": [],
        "baseline_started_at": None,
        "baseline_finished_at": None,
        "fault_activated_at": None,
        "fault_deactivated_at": None,
        "recovery_started_at": None,
    }
    sample_url = (
        f"{target_url}/health/ready" if control_plane_pool else f"{target_url}/checkout"
    )
    request_payload: dict[str, Any] | None = (
        None
        if control_plane_pool
        else {
            "order_id": f"m1-{run_id}",
            "sku": "spur-demo-item",
            "quantity": 1,
            "amount": 42.5,
        }
    )
    duration_seconds = min(
        120, max(30, int(samples * (2 + sample_interval_seconds) + 10))
    )
    artifact["fault_duration_seconds"] = duration_seconds
    control_payload: dict[str, Any] = (
        {"duration_seconds": duration_seconds}
        if control_plane_pool
        else {
            "kind": "checkout_db_pool_exhaustion" if checkout_pool else scenario,
            "duration_seconds": duration_seconds,
            **({"latency_ms": 1_600} if scenario == "payment_latency" else {}),
        }
    )
    activated = False
    timeout = httpx.Timeout(8.0)
    with httpx.Client(timeout=timeout) as client:
        try:
            if warmup_seconds:
                artifact["warmup_started_at"] = datetime.now(UTC).isoformat()
                warmup_end = time.monotonic() + warmup_seconds
                while time.monotonic() < warmup_end:
                    request_sample(
                        client,
                        sample_url,
                        "GET" if request_payload is None else "POST",
                        request_payload,
                    )
                    artifact["warmup_request_count"] += 1
                    time.sleep(min(0.5, max(0.0, warmup_end - time.monotonic())))
                artifact["warmup_finished_at"] = datetime.now(UTC).isoformat()
            artifact["baseline_started_at"] = datetime.now(UTC).isoformat()
            artifact["baseline"] = sample_requests(
                client,
                sample_url,
                "GET" if request_payload is None else "POST",
                request_payload,
                samples,
            )
            artifact["baseline_finished_at"] = datetime.now(UTC).isoformat()
            activation = client.post(control_url, json=control_payload)
            activation.raise_for_status()
            activated = True
            artifact["fault_activated_at"] = datetime.now(UTC).isoformat()
            artifact["during_fault"] = sample_requests(
                client,
                sample_url,
                "GET" if request_payload is None else "POST",
                request_payload,
                samples,
                sample_interval_seconds,
            )
        except httpx.HTTPError as exc:
            artifact["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if activated:
                try:
                    cleanup = client.delete(control_url)
                    cleanup.raise_for_status()
                    artifact["fault_deactivated_at"] = datetime.now(UTC).isoformat()
                except httpx.HTTPError as exc:
                    artifact["cleanup_error"] = f"{type(exc).__name__}: {exc}"
            try:
                artifact["recovery_started_at"] = datetime.now(UTC).isoformat()
                artifact["recovery"] = sample_requests(
                    client,
                    sample_url,
                    "GET" if request_payload is None else "POST",
                    request_payload,
                    samples,
                )
            except httpx.HTTPError as exc:
                artifact["recovery_error"] = f"{type(exc).__name__}: {exc}"
    artifact["finished_at"] = datetime.now(UTC).isoformat()
    return artifact


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "scenario",
        choices=[
            "payment_latency",
            "database_pool_exhaustion",
            "checkout_database_pool_exhaustion",
            "deployment_regression",
        ],
    )
    parser.add_argument("--gateway-url", default="http://localhost:8080")
    parser.add_argument("--payment-url", default="http://localhost:8082")
    parser.add_argument("--backend-url", default="http://localhost:8000")
    parser.add_argument("--checkout-url", default="http://localhost:8081")
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--sample-interval-seconds", type=float, default=2.0)
    parser.add_argument("--warmup-seconds", type=float, default=60.0)
    args = parser.parse_args()
    if not 1 <= args.samples <= 20:
        parser.error("--samples must be between 1 and 20")
    if not 0 <= args.sample_interval_seconds <= 3:
        parser.error("--sample-interval-seconds must be between 0 and 3")
    if not 0 <= args.warmup_seconds <= 300:
        parser.error("--warmup-seconds must be between 0 and 300")

    result = run(
        args.scenario,
        args.gateway_url,
        args.payment_url,
        args.backend_url,
        args.samples,
        args.sample_interval_seconds,
        args.warmup_seconds,
        args.checkout_url,
    )
    output_dir = ROOT / "apps/simulator/evaluation/runs"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"run-{result['run_id']}.json"
    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "run_id": result["run_id"],
                "artifact": str(output_path),
                "result": result,
            },
            indent=2,
        )
    )
    if (
        result.get("error")
        or result.get("cleanup_error")
        or result.get("recovery_error")
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
