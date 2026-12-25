"""Run real simulator faults through correlation and evaluation against the local stack."""

from __future__ import annotations

import argparse
import json
import time
import uuid
from datetime import datetime
from typing import Any

import httpx
from evaluate_correlation import evaluate
from run_scenario import ROOT, run

SCENARIOS = (
    "payment_latency",
    "database_pool_exhaustion",
    "checkout_database_pool_exhaustion",
    "deployment_regression",
)
SCENARIO_SERVICE = {
    "payment_latency": "simulator-payment",
    "database_pool_exhaustion": "spur-api",
    "checkout_database_pool_exhaustion": "simulator-checkout",
    "deployment_regression": "simulator-payment",
}


def _wait_for_correlation(
    client: httpx.Client,
    api_url: str,
    incident_id: str,
    run_id: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    endpoint = f"{api_url}/api/v1/incidents/{incident_id}/runs/{run_id}"
    while time.monotonic() < deadline:
        response = client.get(endpoint)
        response.raise_for_status()
        result = response.json()
        if result.get("status") in {"completed", "partial", "failed"}:
            return result
        time.sleep(1)
    raise TimeoutError(
        f"Correlation run {run_id} did not finish within {timeout_seconds}s"
    )


def benchmark_one(
    scenario: str,
    *,
    gateway_url: str,
    checkout_url: str,
    payment_url: str,
    backend_url: str,
    samples: int,
    interval_seconds: float,
    warmup_seconds: float,
    correlation_timeout_seconds: float,
) -> dict[str, Any]:
    artifact = run(
        scenario,
        gateway_url,
        payment_url,
        backend_url,
        samples,
        interval_seconds,
        warmup_seconds,
        checkout_url,
    )
    artifact_path = (
        ROOT / "apps/simulator/evaluation/runs" / f"run-{artifact['run_id']}.json"
    )
    artifact_path.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    if (
        artifact.get("error")
        or artifact.get("cleanup_error")
        or artifact.get("recovery_error")
    ):
        raise RuntimeError(
            f"Scenario did not complete cleanly: {artifact.get('error') or artifact.get('cleanup_error') or artifact.get('recovery_error')}"
        )
    if not artifact.get("fault_activated_at") or not artifact.get(
        "fault_deactivated_at"
    ):
        raise RuntimeError("Scenario artifact is missing its bounded fault timestamps")
    recovery = artifact.get("recovery", [])
    if not recovery or any(
        int(sample.get("status_code", 0)) != 200 for sample in recovery
    ):
        raise RuntimeError(
            "Scenario did not return to a healthy state during recovery samples"
        )

    api_url = backend_url.rstrip("/")
    incident_payload = {
        "title": "Simulator telemetry verification",
        "description": "Neutral fault-window benchmark interval",
        "environment": "development",
        "service_name": SCENARIO_SERVICE[scenario],
        "starts_at": artifact["fault_activated_at"],
        "ends_at": artifact["fault_deactivated_at"],
    }
    with httpx.Client(timeout=httpx.Timeout(20.0)) as client:
        created = client.post(f"{api_url}/api/v1/incidents", json=incident_payload)
        created.raise_for_status()
        incident_id = str(created.json()["id"])
        started = client.post(f"{api_url}/api/v1/incidents/{incident_id}/correlate")
        started.raise_for_status()
        run_id = str(started.json()["id"])
        correlation = _wait_for_correlation(
            client, api_url, incident_id, run_id, correlation_timeout_seconds
        )
    if correlation.get("status") == "failed":
        raise RuntimeError(
            f"Correlation failed for {scenario}: {correlation.get('connector_errors')}"
        )

    evaluation = evaluate(api_url, scenario, incident_id, run_id, k=10)
    return {
        "scenario": scenario,
        "fault_artifact": str(artifact_path),
        "incident_id": incident_id,
        "correlation_run_id": run_id,
        "correlation_status": correlation.get("status"),
        "evaluation": evaluation,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenario", action="append", choices=SCENARIOS, dest="scenarios"
    )
    parser.add_argument("--gateway-url", default="http://localhost:8080")
    parser.add_argument("--checkout-url", default="http://localhost:8081")
    parser.add_argument("--payment-url", default="http://localhost:8082")
    parser.add_argument("--backend-url", default="http://localhost:8000")
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--sample-interval-seconds", type=float, default=2.0)
    parser.add_argument("--warmup-seconds", type=float, default=60.0)
    parser.add_argument("--correlation-timeout-seconds", type=float, default=90.0)
    args = parser.parse_args()
    if not 1 <= args.samples <= 20:
        parser.error("--samples must be between 1 and 20")
    if not 0 <= args.sample_interval_seconds <= 3:
        parser.error("--sample-interval-seconds must be between 0 and 3")
    if not 0 <= args.warmup_seconds <= 300:
        parser.error("--warmup-seconds must be between 0 and 300")
    if not 5 <= args.correlation_timeout_seconds <= 600:
        parser.error("--correlation-timeout-seconds must be between 5 and 600")

    results: list[dict[str, Any]] = []
    selected_scenarios = args.scenarios or list(SCENARIOS)
    for scenario in selected_scenarios:
        results.append(
            benchmark_one(
                scenario,
                gateway_url=args.gateway_url,
                checkout_url=args.checkout_url,
                payment_url=args.payment_url,
                backend_url=args.backend_url,
                samples=args.samples,
                interval_seconds=args.sample_interval_seconds,
                warmup_seconds=args.warmup_seconds,
                correlation_timeout_seconds=args.correlation_timeout_seconds,
            )
        )

    benchmark = {
        "benchmark_id": str(uuid.uuid4()),
        "created_at": datetime.now().astimezone().isoformat(),
        "evaluation_note": "Relevance evaluation is not root-cause accuracy or causal proof.",
        "scenarios": results,
    }
    output_dir = ROOT / "apps/simulator/evaluation/runs"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"benchmark-{benchmark['benchmark_id']}.json"
    output_path.write_text(json.dumps(benchmark, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(output_path), **benchmark}, indent=2))


if __name__ == "__main__":
    main()
