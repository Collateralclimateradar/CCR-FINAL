
"""Integration tests for authenticated climate location screening."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import ccr.models  # noqa: F401
from ccr.api.v1.climate_location_screening import (
    ASSESSMENT_NOTICE,
    get_climate_data_provider,
)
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
from ccr.services.climate_data_provider import (
    ClimateHazard,
    ClimateHazardResult,
    HazardLevel,
)


class FakeClimateProvider:
    """Deterministic provider used by API integration tests."""

    name = "test-climate-provider"

    def __init__(self):
        self.calls = []

    def assess_location(self, *, latitude, longitude, hazards):
        self.calls.append(
            {
                "latitude": latitude,
                "longitude": longitude,
                "hazards": hazards,
            }
        )
        return [
            ClimateHazardResult(
                source=self.name,
                hazard=ClimateHazard.FLOOD,
                level=HazardLevel.HIGH,
                retrieved_at=datetime(
                    2026, 1, 15, tzinfo=timezone.utc
                ),
                latitude=latitude,
                longitude=longitude,
                raw_category="High",
                reference_url="https://example.com/climate-source",
                assessment_scope="administrative_area",
                administrative_area="Dubai",
                administrative_level="admin1",
            )
        ]


@pytest.fixture
def climate_location_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_db():
        with Session(engine) as session:
            yield session

    provider = FakeClimateProvider()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_climate_data_provider] = (
        lambda: provider
    )

    client = TestClient(app)
    client.test_engine = engine
    client.test_provider = provider

    yield client

    app.dependency_overrides.clear()
    engine.dispose()


def create_bank(client, name="Climate Location Test Bank"):
    with Session(client.test_engine) as db:
        organization = Organization(name=name)
        db.add(organization)
        db.commit()
        db.refresh(organization)
        return str(organization.id)


def create_user(client, organization_id):
    password = "Test-Password-2026!"
    email = f"location-{uuid.uuid4().hex}@example.com"

    with Session(client.test_engine) as db:
        user = User(
            organization_id=uuid.UUID(organization_id),
            email=email,
            full_name="Climate Location Test User",
            role="admin",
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
            external_ref=f"LOCATION-{uuid.uuid4().hex[:12]}",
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


def screening_url(organization_id, collateral_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        f"/collaterals/{collateral_id}"
        "/climate-location-screening"
    )


def screening_history_url(organization_id, collateral_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        f"/collaterals/{collateral_id}"
        "/climate-location-screenings"
    )


def create_saved_screening(
    client,
    organization_id,
    collateral_id,
    screened_at,
):
    """Insert one persisted screening and one hazard result."""

    retrieved_at = screened_at

    with Session(client.test_engine) as db:
        screening = ClimateLocationScreening(
            organization_id=uuid.UUID(organization_id),
            collateral_id=uuid.UUID(collateral_id),
            latitude=Decimal("25.204800"),
            longitude=Decimal("55.270800"),
            screened_at=screened_at,
            retrieved_at=retrieved_at,
            is_synthetic=False,
        )
        db.add(screening)
        db.flush()

        hazard_result = ClimateLocationHazardResult(
            organization_id=uuid.UUID(organization_id),
            collateral_id=uuid.UUID(collateral_id),
            screening_id=screening.id,
            hazard="flood",
            level="high",
            source="test-climate-provider",
            retrieved_at=retrieved_at,
            latitude=Decimal("25.204800"),
            longitude=Decimal("55.270800"),
            raw_category="High",
            reference_url="https://example.com/climate-source",
            assessment_scope="administrative_area",
            administrative_area="Dubai",
            administrative_level="admin1",
        )
        db.add(hazard_result)
        db.commit()
        db.refresh(screening)

        return str(screening.id)


def test_climate_location_screening_requires_authentication(
    climate_location_client,
):
    organization_id = create_bank(climate_location_client)
    collateral_id = create_collateral(
        climate_location_client,
        organization_id,
    )

    response = climate_location_client.post(
        screening_url(organization_id, collateral_id),
        json={"hazards": ["flood"]},
    )

    assert response.status_code == 401
    assert climate_location_client.test_provider.calls == []


def test_duplicate_hazards_are_rejected_as_client_error(
    climate_location_client,
):
    organization_id = create_bank(climate_location_client)
    headers = create_user(climate_location_client, organization_id)
    collateral_id = create_collateral(
        climate_location_client, organization_id
    )

    response = climate_location_client.post(
        screening_url(organization_id, collateral_id),
        headers=headers,
        json={"hazards": ["flood", "flood"]},
    )

    assert response.status_code == 422
    assert climate_location_client.test_provider.calls == []


def test_user_cannot_screen_another_banks_collateral(
    climate_location_client,
):
    bank_a = create_bank(
        climate_location_client,
        "Climate Location Bank A",
    )
    bank_b = create_bank(
        climate_location_client,
        "Climate Location Bank B",
    )

    headers_a = create_user(climate_location_client, bank_a)
    collateral_b = create_collateral(
        climate_location_client,
        bank_b,
    )

    response = climate_location_client.post(
        screening_url(bank_b, collateral_b),
        headers=headers_a,
        json={"hazards": ["flood"]},
    )

    assert response.status_code == 404
    assert climate_location_client.test_provider.calls == []

    with Session(climate_location_client.test_engine) as db:
        events = db.scalars(
            select(AuditLog).where(
                AuditLog.action
                == "collateral.climate_location_screened"
            )
        ).all()

        assert events == []

        screenings = db.scalars(
            select(ClimateLocationScreening)
        ).all()

        hazard_results = db.scalars(
            select(ClimateLocationHazardResult)
        ).all()

        assert screenings == []
        assert hazard_results == []


def test_location_change_during_provider_call_is_rejected(
    climate_location_client,
    monkeypatch,
):
    import ccr.api.v1.climate_location_screening as screening_api
    from ccr.services.climate_location_screening import (
        screen_collateral_location as original_screen,
    )

    organization_id = create_bank(climate_location_client)
    headers = create_user(climate_location_client, organization_id)
    collateral_id = create_collateral(
        climate_location_client, organization_id
    )

    def move_collateral_after_provider_returns(
        db,
        *,
        organization_id,
        collateral_id,
        provider,
        hazards,
    ):
        results = original_screen(
            db,
            organization_id=organization_id,
            collateral_id=collateral_id,
            provider=provider,
            hazards=hazards,
        )
        collateral = db.execute(
            select(Collateral).where(
                Collateral.id == uuid.UUID(collateral_id)
            )
        ).scalar_one()
        collateral.latitude = Decimal("25.300000")
        db.flush()
        return results

    monkeypatch.setattr(
        screening_api,
        "screen_collateral_location",
        move_collateral_after_provider_returns,
    )

    response = climate_location_client.post(
        screening_url(organization_id, collateral_id),
        headers=headers,
        json={"hazards": ["flood"]},
    )

    assert response.status_code == 409
    assert "location changed" in response.json()["detail"].lower()

    with Session(climate_location_client.test_engine) as db:
        assert db.scalars(
            select(ClimateLocationScreening)
        ).all() == []
        assert db.scalars(
            select(ClimateLocationHazardResult)
        ).all() == []


def test_authenticated_user_can_screen_own_collateral_and_persist_results(
    climate_location_client,
):
    organization_id = create_bank(climate_location_client)
    headers = create_user(
        climate_location_client,
        organization_id,
    )
    collateral_id = create_collateral(
        climate_location_client,
        organization_id,
    )

    response = climate_location_client.post(
        screening_url(organization_id, collateral_id),
        headers=headers,
        json={"hazards": ["flood"]},
    )

    assert response.status_code == 200, response.text

    data = response.json()
    assert data["collateral_id"] == collateral_id
    assert data["provider"] == "test-climate-provider"
    assert data["assessment_notice"] == ASSESSMENT_NOTICE
    assert data["screening_id"]

    assert len(data["results"]) == 1

    result = data["results"][0]

    assert result["hazard"] == "flood"
    assert result["level"] == "high"
    assert result["source"] == "test-climate-provider"

    assert result["assessment_scope"] == "administrative_area"
    assert result["administrative_area"] == "Dubai"
    assert result["administrative_level"] == "admin1"

    assert climate_location_client.test_provider.calls == [
        {
            "latitude": 25.2048,
            "longitude": 55.2708,
            "hazards": (ClimateHazard.FLOOD,),
        }
    ]

    with Session(climate_location_client.test_engine) as db:
        screening = db.execute(
            select(ClimateLocationScreening).where(
                ClimateLocationScreening.id
                == uuid.UUID(data["screening_id"]),
                ClimateLocationScreening.organization_id
                == uuid.UUID(organization_id),
                ClimateLocationScreening.collateral_id
                == uuid.UUID(collateral_id),
            )
        ).scalar_one()

        assert screening.latitude == Decimal("25.204800")
        assert screening.longitude == Decimal("55.270800")
        assert screening.is_synthetic is False
        assert screening.screened_at is not None
        assert screening.retrieved_at is not None

        stored_results = db.scalars(
            select(ClimateLocationHazardResult).where(
                ClimateLocationHazardResult.screening_id
                == screening.id
            )
        ).all()

        assert len(stored_results) == 1

        stored = stored_results[0]

        assert stored.organization_id == uuid.UUID(organization_id)
        assert stored.collateral_id == uuid.UUID(collateral_id)
        assert stored.hazard == "flood"
        assert stored.level == "high"
        assert stored.source == "test-climate-provider"
        assert stored.raw_category == "High"
        assert stored.reference_url == (
            "https://example.com/climate-source"
        )
        assert stored.assessment_scope == "administrative_area"
        assert stored.administrative_area == "Dubai"
        assert stored.administrative_level == "admin1"

        events = db.scalars(
            select(AuditLog).where(
                AuditLog.organization_id
                == uuid.UUID(organization_id),
                AuditLog.action
                == "collateral.climate_location_screened",
                AuditLog.entity_id == collateral_id,
            )
        ).all()

        assert len(events) == 1
        assert events[0].after_data["provider"] == (
            "test-climate-provider"
        )
        assert events[0].after_data["screening_id"] == (
            data["screening_id"]
        )
        assert events[0].after_data["result_count"] == 1
        assert events[0].after_data["hazards_requested"] == [
            "flood"
        ]
        assert events[0].after_data["assessment_scopes"] == [
            "administrative_area"
        ]


def test_unknown_collateral_returns_404(
    climate_location_client,
):
    organization_id = create_bank(climate_location_client)
    headers = create_user(
        climate_location_client,
        organization_id,
    )

    response = climate_location_client.post(
        screening_url(organization_id, str(uuid.uuid4())),
        headers=headers,
        json={"hazards": ["flood"]},
    )

    assert response.status_code == 404
    assert climate_location_client.test_provider.calls == []


def test_invalid_hazard_request_is_rejected(
    climate_location_client,
):
    organization_id = create_bank(climate_location_client)
    headers = create_user(
        climate_location_client,
        organization_id,
    )
    collateral_id = create_collateral(
        climate_location_client,
        organization_id,
    )

    response = climate_location_client.post(
        screening_url(organization_id, collateral_id),
        headers=headers,
        json={"hazards": ["earthquake"]},
    )

    assert response.status_code == 422
    assert climate_location_client.test_provider.calls == []


def test_screening_history_requires_authentication(
    climate_location_client,
):
    organization_id = create_bank(climate_location_client)
    collateral_id = create_collateral(
        climate_location_client,
        organization_id,
    )

    response = climate_location_client.get(
        screening_history_url(organization_id, collateral_id),
    )

    assert response.status_code == 401
    assert climate_location_client.test_provider.calls == []


def test_screening_history_returns_persisted_results_without_provider_call(
    climate_location_client,
):
    organization_id = create_bank(climate_location_client)
    headers = create_user(
        climate_location_client,
        organization_id,
    )
    collateral_id = create_collateral(
        climate_location_client,
        organization_id,
    )

    screened_at = datetime(
        2026, 2, 10, 12, 0, tzinfo=timezone.utc
    )
    screening_id = create_saved_screening(
        climate_location_client,
        organization_id,
        collateral_id,
        screened_at,
    )

    response = climate_location_client.get(
        screening_history_url(organization_id, collateral_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text

    data = response.json()

    assert data["collateral_id"] == collateral_id
    assert data["page"] == 1
    assert data["page_size"] == 20
    assert data["total"] == 1
    assert data["pages"] == 1
    assert data["assessment_notice"] == ASSESSMENT_NOTICE

    assert len(data["items"]) == 1

    item = data["items"][0]
    assert item["screening_id"] == screening_id
    assert item["collateral_id"] == collateral_id
    assert item["is_synthetic"] is False
    assert len(item["results"]) == 1

    result = item["results"][0]
    assert result["hazard"] == "flood"
    assert result["level"] == "high"
    assert result["source"] == "test-climate-provider"
    assert result["assessment_scope"] == "administrative_area"
    assert result["administrative_area"] == "Dubai"
    assert result["administrative_level"] == "admin1"

    # Reading history must never call the external climate provider.
    assert climate_location_client.test_provider.calls == []


def test_screening_history_is_ordered_newest_first(
    climate_location_client,
):
    organization_id = create_bank(climate_location_client)
    headers = create_user(
        climate_location_client,
        organization_id,
    )
    collateral_id = create_collateral(
        climate_location_client,
        organization_id,
    )

    older_id = create_saved_screening(
        climate_location_client,
        organization_id,
        collateral_id,
        datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    newest_id = create_saved_screening(
        climate_location_client,
        organization_id,
        collateral_id,
        datetime(2026, 1, 3, tzinfo=timezone.utc),
    )
    middle_id = create_saved_screening(
        climate_location_client,
        organization_id,
        collateral_id,
        datetime(2026, 1, 2, tzinfo=timezone.utc),
    )

    response = climate_location_client.get(
        screening_history_url(organization_id, collateral_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text

    items = response.json()["items"]

    assert [item["screening_id"] for item in items] == [
        newest_id,
        middle_id,
        older_id,
    ]
    assert climate_location_client.test_provider.calls == []


def test_screening_history_pagination_returns_correct_pages(
    climate_location_client,
):
    organization_id = create_bank(climate_location_client)
    headers = create_user(
        climate_location_client,
        organization_id,
    )
    collateral_id = create_collateral(
        climate_location_client,
        organization_id,
    )

    first_id = create_saved_screening(
        climate_location_client,
        organization_id,
        collateral_id,
        datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    second_id = create_saved_screening(
        climate_location_client,
        organization_id,
        collateral_id,
        datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    third_id = create_saved_screening(
        climate_location_client,
        organization_id,
        collateral_id,
        datetime(2026, 1, 3, tzinfo=timezone.utc),
    )

    page_one_response = climate_location_client.get(
        (
            screening_history_url(organization_id, collateral_id)
            + "?page=1&page_size=2"
        ),
        headers=headers,
    )

    assert page_one_response.status_code == 200
    page_one = page_one_response.json()

    assert page_one["total"] == 3
    assert page_one["pages"] == 2
    assert page_one["page"] == 1
    assert page_one["page_size"] == 2
    assert [
        item["screening_id"] for item in page_one["items"]
    ] == [third_id, second_id]

    page_two_response = climate_location_client.get(
        (
            screening_history_url(organization_id, collateral_id)
            + "?page=2&page_size=2"
        ),
        headers=headers,
    )

    assert page_two_response.status_code == 200
    page_two = page_two_response.json()

    assert page_two["total"] == 3
    assert page_two["pages"] == 2
    assert page_two["page"] == 2
    assert page_two["page_size"] == 2
    assert [
        item["screening_id"] for item in page_two["items"]
    ] == [first_id]

    assert climate_location_client.test_provider.calls == []


def test_user_cannot_read_another_banks_screening_history(
    climate_location_client,
):
    bank_a = create_bank(
        climate_location_client,
        "Climate History Bank A",
    )
    bank_b = create_bank(
        climate_location_client,
        "Climate History Bank B",
    )

    headers_a = create_user(climate_location_client, bank_a)
    collateral_b = create_collateral(
        climate_location_client,
        bank_b,
    )

    create_saved_screening(
        climate_location_client,
        bank_b,
        collateral_b,
        datetime(2026, 1, 1, tzinfo=timezone.utc),
    )

    response = climate_location_client.get(
        screening_history_url(bank_b, collateral_b),
        headers=headers_a,
    )

    assert response.status_code == 404
    assert climate_location_client.test_provider.calls == []


def test_screening_history_unknown_collateral_returns_404(
    climate_location_client,
):
    organization_id = create_bank(climate_location_client)
    headers = create_user(
        climate_location_client,
        organization_id,
    )

    response = climate_location_client.get(
        screening_history_url(
            organization_id,
            str(uuid.uuid4()),
        ),
        headers=headers,
    )

    assert response.status_code == 404
    assert climate_location_client.test_provider.calls == []


@pytest.mark.parametrize(
    "query",
    [
        "?page=0",
        "?page_size=0",
        "?page_size=101",
    ],
)
def test_screening_history_rejects_invalid_pagination(
    climate_location_client,
    query,
):
    organization_id = create_bank(climate_location_client)
    headers = create_user(
        climate_location_client,
        organization_id,
    )
    collateral_id = create_collateral(
        climate_location_client,
        organization_id,
    )

    response = climate_location_client.get(
        screening_history_url(organization_id, collateral_id) + query,
        headers=headers,
    )

    assert response.status_code == 422
    assert climate_location_client.test_provider.calls == []
