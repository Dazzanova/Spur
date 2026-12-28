import json
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import SecretStr

from spur.core.config import Settings
from spur.investigation import (
    ContextEvidence,
    InvestigationContext,
    InvestigationProviderError,
    generate_investigation_summary,
)

RUN_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
EVIDENCE_ID = uuid.UUID("00000000-0000-0000-0000-000000000002")
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)


def context(message: str = "Payment latency increased") -> InvestigationContext:
    return InvestigationContext(
        incident_title="Checkout latency investigation",
        environment="development",
        service_name="simulator-payment",
        starts_at=NOW,
        ends_at=NOW,
        timeline=[EVIDENCE_ID],
        evidence=[
            ContextEvidence(
                id=EVIDENCE_ID,
                occurred_at=NOW,
                event_type="metric_anomaly",
                source="prometheus",
                service_name="simulator-payment",
                classification="calculated",
                severity="warning",
                summary="Payment latency exceeded baseline",
                message=message,
            )
        ],
        relationships=[],
    )


def completion(evidence_id: uuid.UUID = EVIDENCE_ID) -> dict[str, object]:
    return {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "summary": "Payment latency rose during the incident window.",
                            "evidence_ids": [str(evidence_id)],
                            "findings": [
                                {
                                    "claim": "Payment latency exceeded its baseline.",
                                    "support_level": "high",
                                    "evidence_ids": [str(evidence_id)],
                                }
                            ],
                            "unknowns": ["What change preceded the latency increase?"],
                        }
                    )
                }
            }
        ]
    }


def settings() -> Settings:
    return Settings(
        _env_file=None,
        openai_api_key=SecretStr("test-openai-key"),
        openai_model="gpt-4o-mini",
    )


@pytest.mark.asyncio
async def test_summary_sends_bounded_context_and_returns_evidence_citations() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=completion())

    result = await generate_investigation_summary(
        context("authorization=Bearer sensitive-value"),
        RUN_ID,
        settings(),
        transport=httpx.MockTransport(handler),
    )

    assert len(requests) == 1
    assert requests[0].url == "https://api.openai.com/v1/chat/completions"
    assert requests[0].headers["Authorization"] == "Bearer test-openai-key"
    sent = json.loads(json.loads(requests[0].content)["messages"][1]["content"])
    assert "sensitive-value" not in json.dumps(sent)
    assert "[REDACTED]" in json.dumps(sent)
    assert result.run_id == RUN_ID
    assert result.evidence_ids == [EVIDENCE_ID]
    assert result.citations[0].id == EVIDENCE_ID
    assert result.citations[0].message == "authorization=[REDACTED]"


@pytest.mark.asyncio
async def test_summary_rejects_citations_not_in_the_correlation_context() -> None:
    unknown_id = uuid.UUID("00000000-0000-0000-0000-000000000099")

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=completion(unknown_id))

    with pytest.raises(InvestigationProviderError, match="unknown evidence citation"):
        await generate_investigation_summary(
            context(), RUN_ID, settings(), transport=httpx.MockTransport(handler)
        )


@pytest.mark.asyncio
async def test_summary_requires_an_api_key() -> None:
    config = Settings(_env_file=None)
    with pytest.raises(InvestigationProviderError, match="not configured"):
        await generate_investigation_summary(context(), RUN_ID, config)
