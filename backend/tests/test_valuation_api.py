
"""API tests for organization-scoped collateral valuations."""

import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

import ccr.models  # noqa: F401
from ccr.core.security import hash_password
from ccr.db.base import Base
from ccr.db.session import get_db
from ccr.main import app
from ccr.models import AuditLog, Collateral, Valuation, User


@pytest.fixture
def valuation_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db

    client = TestClient(app)
    client.test_engine = engine

    yield client

    app.dependency_overrides.clear()
    engine.dispose()


def create_bank(client):
    from ccr.models import Organization

    with Session(client.test_engine) as db:
        organization = Organization(
            name=f"Valuation Bank {uuid.uuid4().hex[:8]}"
        )
        db.add(organization)
        db.commit()
        db.refresh(organization)
        return str(organization.id)


def create_user_headers(
    client,
    organization_id,
    *,
    role="admin",
):
    password = "Test-Password-2026!"
    email = f"valuation-{uuid.uuid4().hex}@example.com"

    with Session(client.test_engine) as db:
        user = User(
            organization_id=uuid.UUID(organization_id),
            email=email,
            full_name="Valuation API Test User",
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


def create_collateral(
    client,
    organization_id,
    *,
    archived=False,
):
    with Session(client.test_engine) as db:
        collateral = Collateral(
            organization_id=uuid.UUID(organization_id),
            external_ref=f"VAL-{uuid.uuid4().hex[:10]}",
            property_type="villa",
            country_code="AE",
            region="Dubai",
            city="Dubai",
            is_synthetic=False,
            is_archived=archived,
        )
        db.add(collateral)
        db.commit()
        db.refresh(collateral)

        return str(collateral.id)


def valuation_url(organization_id, collateral_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        f"/collaterals/{collateral_id}/valuations"
    )


def valid_payload(**overrides):
    payload = {
        "value_amount": "1250000.00",
        "currency": "AED",
        "valuation_date": "2026-11-01",
        "source": "independent-surveyor",
        "is_synthetic": False,
    }
    payload.update(overrides)
    return payload


def test_create_valuation_success(valuation_client):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(),
        headers=headers,
    )

    assert response.status_code == 201, response.text

    data = response.json()

    assert data["collateral_id"] == collateral_id
    assert Decimal(data["value_amount"]) == Decimal("1250000.00")
    assert data["currency"] == "AED"
    assert data["valuation_date"] == "2026-11-01"
    assert data["source"] == "independent-surveyor"
    assert data["is_synthetic"] is False

    with Session(valuation_client.test_engine) as db:
        stored = db.get(Valuation, uuid.UUID(data["id"]))

    assert stored is not None
    assert stored.collateral_id == uuid.UUID(collateral_id)


def test_create_valuation_records_audit_event(valuation_client):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(),
        headers=headers,
    )
    assert response.status_code == 201, response.text

    valuation_id = uuid.UUID(response.json()["id"])

    with Session(valuation_client.test_engine) as db:
        events = db.scalars(
            select(AuditLog).where(
                AuditLog.organization_id == uuid.UUID(organization_id),
                AuditLog.action == "valuation.created",
                AuditLog.entity_type == "valuation",
                AuditLog.entity_id == str(valuation_id),
            )
        ).all()

    assert len(events) == 1
    assert events[0].after_data["collateral_id"] == collateral_id
    assert events[0].after_data["currency"] == "AED"
    assert events[0].after_data["value_amount"] == "1250000.00"


def test_list_valuations(valuation_client):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    url = valuation_url(organization_id, collateral_id)

    first = valuation_client.post(
        url,
        json=valid_payload(
            value_amount="100000.00",
            valuation_date="2026-01-01",
        ),
        headers=headers,
    )
    second = valuation_client.post(
        url,
        json=valid_payload(
            value_amount="200000.00",
            valuation_date="2026-02-01",
        ),
        headers=headers,
    )

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text

    response = valuation_client.get(url, headers=headers)

    assert response.status_code == 200, response.text
    assert len(response.json()) == 2

    assert response.json()[0]["valuation_date"] == "2026-02-01"
    assert response.json()[1]["valuation_date"] == "2026-01-01"


@pytest.mark.parametrize(
    "value",
    [
        "-1",
        "-0.01",
        "NaN",
        "Infinity",
        "-Infinity",
    ],
)
def test_rejects_invalid_valuation_amount(
    valuation_client,
    value,
):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(value_amount=value),
        headers=headers,
    )

    assert response.status_code == 422, response.text

    with Session(valuation_client.test_engine) as db:
        records = db.scalars(select(Valuation)).all()

    assert records == []


def test_accepts_zero_valuation_amount(valuation_client):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(value_amount="0.00"),
        headers=headers,
    )

    assert response.status_code == 201, response.text
    assert Decimal(response.json()["value_amount"]) == Decimal("0.00")


@pytest.mark.parametrize(
    "currency",
    [
        "aed",
        "AE",
        "AEDE",
        "123",
        "",
    ],
)
def test_rejects_invalid_currency(valuation_client, currency):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(currency=currency),
        headers=headers,
    )

    assert response.status_code == 422, response.text


def test_rejects_source_longer_than_100_characters(
    valuation_client,
):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(source="S" * 101),
        headers=headers,
    )

    assert response.status_code == 422, response.text


def test_accepts_source_at_100_characters(valuation_client):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    source = "S" * 100

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(source=source),
        headers=headers,
    )

    assert response.status_code == 201, response.text
    assert response.json()["source"] == source


def test_accepts_null_source(valuation_client):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(source=None),
        headers=headers,
    )

    assert response.status_code == 201, response.text
    assert response.json()["source"] is None


def test_rejects_extra_payload_fields(valuation_client):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(unexpected_field="not-allowed"),
        headers=headers,
    )

    assert response.status_code == 422, response.text


def test_rejects_missing_synthetic_flag(valuation_client):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    payload = valid_payload()
    payload.pop("is_synthetic")

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=payload,
        headers=headers,
    )

    assert response.status_code == 422, response.text


def test_archived_collateral_cannot_receive_valuation(
    valuation_client,
):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
        archived=True,
    )

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(),
        headers=headers,
    )

    assert response.status_code == 404, response.text

    with Session(valuation_client.test_engine) as db:
        records = db.scalars(select(Valuation)).all()

    assert records == []


def test_cannot_access_another_organizations_collateral_valuations(
    valuation_client,
):
    organization_a = create_bank(valuation_client)
    organization_b = create_bank(valuation_client)

    headers_a = create_user_headers(
        valuation_client,
        organization_a,
    )
    collateral_b = create_collateral(
        valuation_client,
        organization_b,
    )

    response = valuation_client.get(
        valuation_url(organization_a, collateral_b),
        headers=headers_a,
    )

    assert response.status_code == 404


def test_viewer_cannot_create_valuation(valuation_client):
    organization_id = create_bank(valuation_client)
    viewer_headers = create_user_headers(
        valuation_client,
        organization_id,
        role="viewer",
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(),
        headers=viewer_headers,
    )

    assert response.status_code == 403


def test_valuation_endpoint_requires_authentication(
    valuation_client,
):
    organization_id = create_bank(valuation_client)
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    response = valuation_client.post(
        valuation_url(organization_id, collateral_id),
        json=valid_payload(),
    )

    assert response.status_code == 401


def test_valuation_history_is_append_only(valuation_client):
    organization_id = create_bank(valuation_client)
    headers = create_user_headers(
        valuation_client,
        organization_id,
    )
    collateral_id = create_collateral(
        valuation_client,
        organization_id,
    )

    url = valuation_url(organization_id, collateral_id)

    for amount, valuation_date in [
        ("100000.00", "2026-01-01"),
        ("150000.00", "2026-02-01"),
    ]:
        response = valuation_client.post(
            url,
            json=valid_payload(
                value_amount=amount,
                valuation_date=valuation_date,
            ),
            headers=headers,
        )
        assert response.status_code == 201, response.text

    with Session(valuation_client.test_engine) as db:
        records = db.scalars(
            select(Valuation).where(
                Valuation.collateral_id == uuid.UUID(collateral_id)
            )
        ).all()

    assert len(records) == 2
    assert {
        record.value_amount for record in records
    } == {
        Decimal("100000.00"),
        Decimal("150000.00"),
    }
