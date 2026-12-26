
"""API tests for AI explanations of saved climate screenings."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

import ccr.models  # noqa: F401
from ccr.ai.dependencies import get_ai_provider
from ccr.ai.providers.base import AIRequest, AIResponse
from ccr.core.security import hash_password
from ccr.db.base import Base
from ccr.db.session import get_db
from ccr.main import app
from ccr.models import (
    AuditLog,
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Collateral,
    Organization,
    User,
)


class FakeAIProvider:
    """Deterministic AI provider for endpoint tests."""

    provider_name = "test-ai-provider"

    def __init__(self, *, should_fail=False):
        self.should_fail = should_fail
        self.requests = []

    async def generate(self, request: AIRequest) -> AIResponse:
        self.requests.append(request)

        if self.should_fail:
            raise RuntimeError("Simulated AI provider failure.")

        return AIResponse(
            content="The saved screening indicates elevated flood exposure.",
            provider=self.provider_name,
            model="test-model",
            input_tokens=120,
            output_tokens=35,
            finish_reason="completed",
        )


@pytest.fixture
def ai_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_db():
        with Session(engine) as session:
            yield session

    provider = FakeAIProvider()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_ai_provider] = lambda: provider

    client = TestClient(app)
    client.test_engine = engine
    client.test_provider = provider

    yield client

    app.dependency_overrides.clear()
    engine.dispose()


def create_organization(client, name="AI Test Organization"):
    with Session(client.test_engine) as db:
        organization = Organization(
            name=f"{name} {uuid.uuid4().hex[:8]}"
        )
        db.add(organization)
        db.commit()
        db.refresh(organization)
        return str(organization.id)


def create_user(client, organization_id, role):
    password = "Test-Password-2026!"
    email = f"{role}-{uuid.uuid4().hex}@example.com"

    with Session(client.test_engine) as db:
        user = User(
            organization_id=uuid.UUID(organization_id),
            email=email,
            full_name=f"AI Screening {role}",
            role=role,
            is_active=True,
            password_hash=hash_password(password),
        )
        db.add(user)
        db.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": password,
        },
    )
    assert response.status_code == 200, response.text

    return {
        "Authorization": (
            f"Bearer {response.json()['access_token']}"
        )
    }


def create_collateral(client, organization_id):
    with Session(client.test_engine) as db:
        collateral = Collateral(
            organization_id=uuid.UUID(organization_id),
            external_ref=f"AI-{uuid.uuid4().hex[:12]}",
            property_type="villa",
            country_code="AE",
            region="Dubai",
            city="Dubai",
            latitude=Decimal("25.204800"),
            longitude=Decimal("55.270800"),
            is_synthetic=False,
        )
        db.add(collateral)
        db.commit()
        db.refresh(collateral)
        return str(collateral.id)


def create_screening(
    client,
    organization_id,
    collateral_id,
    *,
    with_findings=True,
):
    now = datetime.now(timezone.utc)

    with Session(client.test_engine) as db:
        screening = ClimateLocationScreening(
            organization_id=uuid.UUID(organization_id),
            collateral_id=uuid.UUID(collateral_id),
            latitude=Decimal("25.204800"),
            longitude=Decimal("55.270800"),
            screened_at=now,
            retrieved_at=now,
            is_synthetic=False,
        )
        db.add(screening)
        db.flush()

        if with_findings:
            db.add(
                ClimateLocationHazardResult(
                    organization_id=uuid.UUID(organization_id),
                    collateral_id=uuid.UUID(collateral_id),
                    screening_id=screening.id,
                    hazard="flood",
                    level="high",
                    source="test-climate-provider",
                    retrieved_at=now,
                    latitude=Decimal("25.204800"),
                    longitude=Decimal("55.270800"),
                    raw_category="High",
                    reference_url="https://example.com/climate-source",
                    assessment_scope="administrative_area",
                    administrative_area="Dubai",
                    administrative_level="admin1",
                )
            )

        db.commit()
        db.refresh(screening)
        return str(screening.id)


def analysis_url(organization_id, collateral_id, screening_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        f"/collaterals/{collateral_id}"
        f"/climate-location-screenings/{screening_id}"
        "/ai-analysis"
    )


def setup_saved_screening(client, role="admin", *, with_findings=True):
    organization_id = create_organization(client)
    headers = create_user(client, organization_id, role)
    collateral_id = create_collateral(client, organization_id)
    screening_id = create_screening(
        client,
        organization_id,
        collateral_id,
        with_findings=with_findings,
    )

    return organization_id, headers, collateral_id, screening_id


@pytest.mark.parametrize("role", ["admin", "analyst"])
def test_admin_and_analyst_can_analyze_saved_screening(
    ai_client,
    role,
):
    organization_id, headers, collateral_id, screening_id = (
        setup_saved_screening(ai_client, role)
    )

    response = ai_client.post(
        analysis_url(
            organization_id,
            collateral_id,
            screening_id,
        ),
        headers=headers,
    )

    assert response.status_code == 200, response.text

    body = response.json()
    assert body["collateral_id"] == collateral_id
    assert body["screening_id"] == screening_id
    assert body["provider"] == "test-ai-provider"
    assert body["model"] == "test-model"
    assert "elevated flood exposure" in body["analysis"]
    assert body["input_tokens"] == 120
    assert body["output_tokens"] == 35
    assert len(ai_client.test_provider.requests) == 1

    with Session(ai_client.test_engine) as db:
        events = db.scalars(
            select(AuditLog).where(
                AuditLog.organization_id
                == uuid.UUID(organization_id),
                AuditLog.action
                == "collateral.climate_screening_ai_analyzed",
            )
        ).all()

        assert len(events) == 1
        assert events[0].entity_id == screening_id
        assert events[0].after_data["provider"] == "test-ai-provider"
        assert "analysis" not in events[0].after_data
        assert "prompt" not in events[0].after_data


def test_viewer_cannot_analyze_saved_screening(ai_client):
    organization_id, headers, collateral_id, screening_id = (
        setup_saved_screening(ai_client, "viewer")
    )

    response = ai_client.post(
        analysis_url(
            organization_id,
            collateral_id,
            screening_id,
        ),
        headers=headers,
    )

    assert response.status_code == 403
    assert ai_client.test_provider.requests == []


def test_analysis_rejects_collateral_from_another_organization(
    ai_client,
):
    organization_id = create_organization(ai_client, "First Bank")
    headers = create_user(ai_client, organization_id, "admin")

    other_organization_id = create_organization(
        ai_client,
        "Second Bank",
    )
    other_collateral_id = create_collateral(
        ai_client,
        other_organization_id,
    )
    screening_id = create_screening(
        ai_client,
        other_organization_id,
        other_collateral_id,
    )

    response = ai_client.post(
        analysis_url(
            organization_id,
            other_collateral_id,
            screening_id,
        ),
        headers=headers,
    )

    assert response.status_code == 404
    assert ai_client.test_provider.requests == []


def test_analysis_returns_404_for_missing_screening(ai_client):
    organization_id = create_organization(ai_client)
    headers = create_user(ai_client, organization_id, "admin")
    collateral_id = create_collateral(ai_client, organization_id)

    response = ai_client.post(
        analysis_url(
            organization_id,
            collateral_id,
            str(uuid.uuid4()),
        ),
        headers=headers,
    )

    assert response.status_code == 404
    assert ai_client.test_provider.requests == []


def test_analysis_returns_422_when_screening_has_no_findings(
    ai_client,
):
    organization_id, headers, collateral_id, screening_id = (
        setup_saved_screening(
            ai_client,
            with_findings=False,
        )
    )

    response = ai_client.post(
        analysis_url(
            organization_id,
            collateral_id,
            screening_id,
        ),
        headers=headers,
    )

    assert response.status_code == 422
    assert ai_client.test_provider.requests == []


def test_analysis_returns_502_when_provider_fails(ai_client):
    organization_id, headers, collateral_id, screening_id = (
        setup_saved_screening(ai_client)
    )
    ai_client.test_provider.should_fail = True

    response = ai_client.post(
        analysis_url(
            organization_id,
            collateral_id,
            screening_id,
        ),
        headers=headers,
    )

    assert response.status_code == 502
    assert response.json()["detail"] == (
        "AI analysis is temporarily unavailable."
    )

    with Session(ai_client.test_engine) as db:
        events = db.scalars(
            select(AuditLog).where(
                AuditLog.organization_id
                == uuid.UUID(organization_id),
                AuditLog.action
                == "collateral.climate_screening_ai_analyzed",
            )
        ).all()

        assert events == []


def test_an_analysis_counts_in_the_daily_ai_budget(ai_client, monkeypatch):
    from ccr.services import ai_budget

    monkeypatch.setattr(ai_budget, "AI_DAILY_BUDGET", 2)
    organization_id, headers, *ids = setup_saved_screening(ai_client)
    url = analysis_url(organization_id, *ids)
    provider = ai_client.test_provider

    codes = [ai_client.post(url, headers=headers).status_code]
    provider.should_fail = True
    codes.append(ai_client.post(url, headers=headers).status_code)
    provider.should_fail = False
    codes.append(ai_client.post(url, headers=headers).status_code)

    assert codes == [200, 502, 429]
    assert len(provider.requests) == 2
