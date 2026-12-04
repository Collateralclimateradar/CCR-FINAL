
import asyncio
import json
import uuid

import pytest

from ccr.ai.providers.base import AIRequest, AIResponse
from ccr.ai.services.climate_analysis import (
    ClimateHazardFinding,
    analyze_climate_screening,
)


class FakeAIProvider:
    provider_name = "fake-provider"

    def __init__(self):
        self.request = None

    async def generate(self, request: AIRequest) -> AIResponse:
        self.request = request
        return AIResponse(
            content="Climate screening analysis completed.",
            provider=self.provider_name,
            model="fake-model",
            input_tokens=100,
            output_tokens=50,
            finish_reason="stop",
        )


def make_finding(hazard="flood"):
    return ClimateHazardFinding(
        hazard=hazard,
        level="High",
        source="ThinkHazard",
        assessment_scope="Administrative area",
        retrieved_at="2026-12-05T00:00:00Z",
        administrative_area="Ajman",
        administrative_level="Emirate",
        raw_category="High",
        reference_url="https://example.com/source",
    )


def test_analyze_climate_screening_returns_provider_response():
    provider = FakeAIProvider()
    collateral_id = uuid.uuid4()
    screening_id = uuid.uuid4()

    result = asyncio.run(
        analyze_climate_screening(
            provider,
            collateral_id=collateral_id,
            screening_id=screening_id,
            screened_at="2026-12-05T00:00:00Z",
            findings=[make_finding()],
        )
    )

    assert isinstance(result, AIResponse)
    assert result.provider == "fake-provider"
    assert result.content == "Climate screening analysis completed."
    assert provider.request is not None


def test_analyze_climate_screening_sends_validated_data():
    provider = FakeAIProvider()
    collateral_id = uuid.uuid4()
    screening_id = uuid.uuid4()

    asyncio.run(
        analyze_climate_screening(
            provider,
            collateral_id=collateral_id,
            screening_id=screening_id,
            screened_at="2026-12-05T00:00:00Z",
            findings=[make_finding()],
        )
    )

    user_message = provider.request.messages[1]
    data = json.loads(user_message.content.split("\n\n", 1)[1])

    assert data["collateral_id"] == str(collateral_id)
    assert data["screening_id"] == str(screening_id)
    assert data["findings"][0]["hazard"] == "flood"
    assert data["findings"][0]["source"] == "ThinkHazard"


def test_analyze_climate_screening_uses_system_prompt():
    provider = FakeAIProvider()

    asyncio.run(
        analyze_climate_screening(
            provider,
            collateral_id=uuid.uuid4(),
            screening_id=uuid.uuid4(),
            screened_at="2026-12-05T00:00:00Z",
            findings=[make_finding()],
        )
    )

    system_message = provider.request.messages[0]

    assert system_message.role == "system"
    assert "Never invent" in system_message.content
    assert "Do not convert hazard categories into numeric risk scores" in (
        system_message.content
    )


def test_analyze_climate_screening_rejects_empty_findings():
    provider = FakeAIProvider()

    with pytest.raises(
        ValueError,
        match="At least one hazard finding is required",
    ):
        asyncio.run(
            analyze_climate_screening(
                provider,
                collateral_id=uuid.uuid4(),
                screening_id=uuid.uuid4(),
                screened_at="2026-12-05T00:00:00Z",
                findings=[],
            )
        )

    assert provider.request is None


def test_analyze_climate_screening_rejects_duplicate_hazards():
    provider = FakeAIProvider()

    with pytest.raises(
        ValueError,
        match="Duplicate hazard findings are not allowed",
    ):
        asyncio.run(
            analyze_climate_screening(
                provider,
                collateral_id=uuid.uuid4(),
                screening_id=uuid.uuid4(),
                screened_at="2026-12-05T00:00:00Z",
                findings=[
                    make_finding("flood"),
                    make_finding("flood"),
                ],
            )
        )

    assert provider.request is None


def test_analyze_climate_screening_rejects_empty_screened_at():
    provider = FakeAIProvider()

    with pytest.raises(
        ValueError,
        match="screened_at cannot be empty",
    ):
        asyncio.run(
            analyze_climate_screening(
                provider,
                collateral_id=uuid.uuid4(),
                screening_id=uuid.uuid4(),
                screened_at=" ",
                findings=[make_finding()],
            )
        )

    assert provider.request is None


@pytest.mark.parametrize(
    "field",
    [
        "hazard",
        "level",
        "source",
        "assessment_scope",
        "retrieved_at",
    ],
)
def test_climate_hazard_finding_rejects_empty_required_fields(field):
    values = {
        "hazard": "flood",
        "level": "High",
        "source": "ThinkHazard",
        "assessment_scope": "Administrative area",
        "retrieved_at": "2026-12-05T00:00:00Z",
    }
    values[field] = " "

    with pytest.raises(
        ValueError,
        match="Hazard finding contains an empty required value",
    ):
        ClimateHazardFinding(**values)
