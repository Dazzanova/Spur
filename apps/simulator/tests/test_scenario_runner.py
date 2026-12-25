from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[3]
RUNNER_SPEC = spec_from_file_location("spur_scenario_runner", ROOT / "scripts/run_scenario.py")
assert RUNNER_SPEC is not None and RUNNER_SPEC.loader is not None
runner = module_from_spec(RUNNER_SPEC)
RUNNER_SPEC.loader.exec_module(runner)


class FakeResponse:
    status_code = 200

    def raise_for_status(self) -> None:
        return None


class FakeClient:
    instances: list[Any] = []

    def __init__(self, **_: Any) -> None:
        self.sample_count = 0
        self.deleted = False
        self.instances.append(self)

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def request(self, *_: Any, **__: Any) -> FakeResponse:
        self.sample_count += 1
        if self.sample_count == 2:
            raise httpx.ConnectError("sample failure")
        return FakeResponse()

    def post(self, *_: Any, **__: Any) -> FakeResponse:
        return FakeResponse()

    def delete(self, *_: Any, **__: Any) -> FakeResponse:
        self.deleted = True
        return FakeResponse()


class SuccessfulClient(FakeClient):
    def request(self, *_: Any, **__: Any) -> FakeResponse:
        self.sample_count += 1
        return FakeResponse()


def test_runner_always_deactivates_and_samples_recovery(monkeypatch: Any) -> None:
    monkeypatch.setattr(runner.httpx, "Client", FakeClient)
    result = runner.run(
        "payment_latency",
        "http://gateway",
        "http://payment",
        "http://backend",
        1,
    )

    assert result["error"].startswith("ConnectError")
    assert FakeClient.instances[-1].deleted is True
    assert len(result["recovery"]) == 1
    assert result["recovery"][0]["status_code"] == 200


def test_runner_spaces_fault_samples_for_scrape_visibility(monkeypatch: Any) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(runner.httpx, "Client", SuccessfulClient)
    monkeypatch.setattr(runner.time, "sleep", sleeps.append)

    result = runner.run(
        "deployment_regression",
        "http://gateway",
        "http://payment",
        "http://backend",
        3,
        2.0,
    )

    assert len(result["during_fault"]) == 3
    assert sleeps == [2.0, 2.0]
    assert result["fault_duration_seconds"] == 30
