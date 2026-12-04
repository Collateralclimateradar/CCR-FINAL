
"""Tests for analyzing persisted climate screening records."""

import asyncio
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import ccr.models  # noqa: F401
from ccr.ai.providers.base import AIRequest, AIResponse
from ccr.ai.services.saved_climate_screening import (
    ClimateScreeningHasNoFindingsError,
    ClimateScreeningNotFoundError,
    analyze_saved_climate_screening,
)
from ccr.db.base import Base
from ccr.models import (
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Collateral,
    Organization,
)


class FakeAIProvider:
    """Fake AI provider that captures the generated request."""

    provider_name = "fake-provider"

    def __init__(self):
        self.request = None
        self.calls = 0

    async def generate(self, request: AIRequest) -> AIResponse:
        self.request = request
        self.calls += 1

        return AIResponse(
            content="Climate screening analysis completed.",
            provider=self.provider_name,
            model="fake-model",
            input_tokens=100,
            output_tokens=50,
            finish_reason="stop",
        )


@pytest.fixture
def screening_db():
    """Create an isolated in-memory database for each test."""

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(engine)

    with Session(engine) as db:
        yield db

    engine.dispose()


def create_saved_screening(
    db: Session,
    *,
    include_finding: bool = True,
):
    """Create an organization, collateral, and persisted screening."""

    organization = Organization(
        name=f"Test Organization {uuid.uuid4().hex[:8]}"
    )
    db.add(organization)
    db.flush()

    collateral = Collateral(
        organization_id=organization.id,
        external_ref=f"TEST-{uuid.uuid4().hex[:12]}",
        property_type="villa",
        country_code="AE",
        region="Dubai",
        city="Dubai",
        latitude=Decimal("25.204800"),
        longitude=Decimal("55.270800"),
        is_synthetic=False,
        is_archived=False,
    )
    db.add(collateral)
    db.flush()

    screened_at = datetime(
        2026, 2, 10, 12, 0, tzinfo=timezone.utc
    )

    screening = ClimateLocationScreening(
        organization_id=organization.id,
        collateral_id=collateral.id,
        latitude=collateral.latitude,
        longitude=collateral.longitude,
        screened_at=screened_at,
        retrieved_at=screened_at,
        is_synthetic=False,
    )
    db.add(screening)
    db.flush()

    if include_finding:
        db.add(
            ClimateLocationHazardResult(
                organization_id=organization.id,
                collateral_id=collateral.id,
                screening_id=screening.id,
                hazard="flood",
                level="high",
                source="test-climate-provider",
                retrieved_at=screened_at,
                latitude=collateral.latitude,
                longitude=collateral.longitude,
                raw_category="High",
                reference_url="https://example.com/climate-source",
                assessment_scope="administrative_area",
                administrative_area="Dubai",
                administrative_level="admin1",
            )
        )

    db.commit()

    return organization, collateral, screening


def test_analyze_saved_screening_uses_persisted_findings(
    screening_db,
):
    organization, collateral, screening = create_saved_screening(
        screening_db
    )
    provider = FakeAIProvider()

    result = asyncio.run(
        analyze_saved_climate_screening(
            screening_db,
            provider,
            organization_id=organization.id,
            collateral_id=collateral.id,
            screening_id=screening.id,
        )
    )

    assert isinstance(result, AIResponse)
    assert result.provider == "fake-provider"
    assert result.content == "Climate screening analysis completed."
    assert provider.calls == 1
    assert provider.request is not None

    user_message = provider.request.messages[1]
    data = json.loads(user_message.content.split("\n\n", 1)[1])

    assert data["collateral_id"] == str(collateral.id)
    assert data["screening_id"] == str(screening.id)
    assert data["findings"][0]["hazard"] == "flood"
    assert data["findings"][0]["level"] == "high"
    assert data["findings"][0]["source"] == (
        "test-climate-provider"
    )
    assert data["findings"][0]["administrative_area"] == "Dubai"


def test_analyze_saved_screening_rejects_another_organization(
    screening_db,
):
    organization, collateral, screening = create_saved_screening(
        screening_db
    )
    provider = FakeAIProvider()

    with pytest.raises(ClimateScreeningNotFoundError):
        asyncio.run(
            analyze_saved_climate_screening(
                screening_db,
                provider,
                organization_id=uuid.uuid4(),
                collateral_id=collateral.id,
                screening_id=screening.id,
            )
        )

    assert provider.calls == 0


def test_analyze_saved_screening_rejects_unknown_collateral(
    screening_db,
):
    organization, _, screening = create_saved_screening(
        screening_db
    )
    provider = FakeAIProvider()

    with pytest.raises(ClimateScreeningNotFoundError):
        asyncio.run(
            analyze_saved_climate_screening(
                screening_db,
                provider,
                organization_id=organization.id,
                collateral_id=uuid.uuid4(),
                screening_id=screening.id,
            )
        )

    assert provider.calls == 0


def test_analyze_saved_screening_rejects_unknown_screening(
    screening_db,
):
    organization, collateral, _ = create_saved_screening(
        screening_db
    )
    provider = FakeAIProvider()

    with pytest.raises(ClimateScreeningNotFoundError):
        asyncio.run(
            analyze_saved_climate_screening(
                screening_db,
                provider,
                organization_id=organization.id,
                collateral_id=collateral.id,
                screening_id=uuid.uuid4(),
            )
        )

    assert provider.calls == 0


def test_analyze_saved_screening_rejects_screening_without_findings(
    screening_db,
):
    organization, collateral, screening = create_saved_screening(
        screening_db,
        include_finding=False,
    )
    provider = FakeAIProvider()

    with pytest.raises(ClimateScreeningHasNoFindingsError):
        asyncio.run(
            analyze_saved_climate_screening(
                screening_db,
                provider,
                organization_id=organization.id,
                collateral_id=collateral.id,
                screening_id=screening.id,
            )
        )

    assert provider.calls == 0


def test_analyze_saved_screening_rejects_archived_collateral(
    screening_db,
):
    organization, collateral, screening = create_saved_screening(
        screening_db
    )
    collateral.is_archived = True
    screening_db.commit()

    provider = FakeAIProvider()

    with pytest.raises(ClimateScreeningNotFoundError):
        asyncio.run(
            analyze_saved_climate_screening(
                screening_db,
                provider,
                organization_id=organization.id,
                collateral_id=collateral.id,
                screening_id=screening.id,
            )
        )

    assert provider.calls == 0
