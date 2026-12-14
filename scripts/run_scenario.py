"""Run one controlled M1 scenario and save observations, never evaluation labels."""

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


def request_sample(client: httpx.Client, url: str, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    response = client.request(method, url, json=payload)
    return {
        "status_code": response.status_code,
        "duration_ms": round((time.perf_counter() - started) * 1_000, 2),
    }


def run(
    scenario: str, gateway_url: str, payment_url: str, backend_url: str, samples: int
) -> dict[str, Any]:
    run_id = str(uuid.uuid4())
    started_at = datetime.now(UTC).isoformat()
    target_url = backend_url if scenario == "database_pool_exhaustion" else gateway_url
    control_url = (
        f"{backend_url}/admin/faults"
        if scenario == "database_pool_exhaustion"
        else f"{payment_url}/admin/faults"
    )
    artifact: dict[str, Any] = {
        "run_id": run_id,
        "scenario": scenario,
        "started_at": started_at,
        "samples": samples,
        "baseline": [],
        "during_fault": [],
        "recovery": [],
    }
    sample_url = (
        f"{target_url}/health/ready"
        if scenario == "database_pool_exhaustion"
        else f"{target_url}/checkout"
    )
    request_payload: dict[str, Any] | None = None if scenario == "database_pool_exhaustion" else {
        "order_id": f"m1-{run_id}",
        "sku": "spur-demo-item",
        "quantity": 1,
        "amount": 42.5,
    }
    control_payload: dict[str, Any] = (
        {"duration_seconds": 30}
        if scenario == "database_pool_exhaustion"
        else {
            "kind": scenario,
            "duration_seconds": 30,
            **({"latency_ms": 1_600} if scenario == "payment_latency" else {}),
        }
    )
    activated = False
    timeout = httpx.Timeout(8.0)
    with httpx.Client(timeout=timeout) as client:
        try:
            artifact["baseline"] = [
                request_sample(client, sample_url, "GET" if request_payload is None else "POST", request_payload)
                for _ in range(samples)
            ]
            activation = client.post(control_url, json=control_payload)
            activation.raise_for_status()
            activated = True
            artifact["during_fault"] = [
                request_sample(client, sample_url, "GET" if request_payload is None else "POST", request_payload)
                for _ in range(samples)
            ]
        except Exception as exc:
            artifact["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if activated:
                try:
                    cleanup = client.delete(control_url)
                    cleanup.raise_for_status()
                except Exception as exc:
                    artifact["cleanup_error"] = f"{type(exc).__name__}: {exc}"
            try:
                artifact["recovery"] = [
                    request_sample(client, sample_url, "GET" if request_payload is None else "POST", request_payload)
                    for _ in range(samples)
                ]
            except Exception as exc:
                artifact["recovery_error"] = f"{type(exc).__name__}: {exc}"
    artifact["finished_at"] = datetime.now(UTC).isoformat()
    return artifact


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "scenario",
        choices=["payment_latency", "database_pool_exhaustion", "deployment_regression"],
    )
    parser.add_argument("--gateway-url", default="http://localhost:8080")
    parser.add_argument("--payment-url", default="http://localhost:8082")
    parser.add_argument("--backend-url", default="http://localhost:8000")
    parser.add_argument("--samples", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.samples <= 20:
        parser.error("--samples must be between 1 and 20")

    result = run(
        args.scenario, args.gateway_url, args.payment_url, args.backend_url, args.samples
    )
    output_dir = ROOT / "apps/simulator/evaluation/runs"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"run-{result['run_id']}.json"
    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"run_id": result["run_id"], "artifact": str(output_path), "result": result}, indent=2))
    if result.get("error") or result.get("cleanup_error") or result.get("recovery_error"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
