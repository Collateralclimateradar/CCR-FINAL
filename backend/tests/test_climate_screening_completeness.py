"""Incomplete, outdated and out-of-coverage screenings are made visible."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from ccr.api.v1.climate_location_screening import get_climate_data_provider
from ccr.main import app
from ccr.models import (
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Organization,
)
from ccr.services.administrative_division import (
    AdministrativeDivision,
    AdministrativeDivisionNotFoundError,
)
from ccr.services.climate_data_provider import (
    ClimateDataNotCoveredError,
    ClimateHazard,
)
from ccr.services.thinkhazard_client import ThinkHazardClient
from ccr.services.thinkhazard_provider import ThinkHazardProvider
from sqlalchemy.orm import Session
from tests.support import org_url


def save_screening(env, org, collateral, hazards, age_days=0, level="high"):
    at = datetime.now(timezone.utc) - timedelta(days=age_days)
    where = {"latitude": Decimal("25.204800"), "longitude": Decimal("55.270800")}
    screening = env.add(
        ClimateLocationScreening(
            organization_id=org,
            collateral_id=collateral,
            screened_at=at,
            retrieved_at=at,
            is_synthetic=True,
            **where,
        )
    )
    for hazard in hazards:
        env.add(
            ClimateLocationHazardResult(
                organization_id=org,
                collateral_id=collateral,
                screening_id=screening.id,
                hazard=hazard,
                level=level,
                source="test",
                retrieved_at=at,
                **where,
            )
        )
    return screening.id


ALL = ("flood", "coastal", "extreme_heat")


def read(env, org, path):
    response = env.client.get(org_url(org, path), headers=env.headers(org, "viewer"))
    assert response.status_code == 200, response.text
    return response.json()


def test_partial_screening_is_reported_as_incomplete(api_env):
    org = api_env.bank()
    partial, complete, never = (api_env.collateral(org) for _ in range(3))
    save_screening(api_env, org, partial, ["flood"])
    save_screening(api_env, org, complete, ALL)

    report = read(api_env, org, "/collateral-climate-exposure")
    missing = {i["collateral_id"]: i["missing_hazards"] for i in report["items"]}
    assert missing == {
        str(partial): ["coastal", "extreme_heat"],
        str(complete): [],
        str(never): ["coastal", "extreme_heat", "flood"],
    }
    assert report["complete_screening_count"] == 1
    assert report["incomplete_screening_count"] == 1

    status = read(
        api_env, org, f"/collaterals/{partial}/climate-location-screening-status"
    )
    assert status["missing_hazards"] == ["coastal", "extreme_heat"]


def test_exposure_report_applies_the_banks_freshness_policy(api_env):
    org = api_env.bank()
    collateral = api_env.collateral(org)
    save_screening(api_env, org, collateral, ALL, age_days=40)
    path = "/collateral-climate-exposure"

    assert read(api_env, org, path)["collaterals_needing_screening"] == 0

    with Session(api_env.engine) as db:
        db.get(Organization, org).climate_screening_max_age_days = 30
        db.commit()

    report = read(api_env, org, path)
    assert report["collaterals_needing_screening"] == 1
    assert report["items"][0]["screening_freshness"] == "stale"
    assert report["items"][0]["screening_age_days"] == 40


@pytest.mark.parametrize("value", [3651, 99999999999])
def test_unusable_policy_age_is_rejected(api_env, value):
    org = api_env.bank()
    response = api_env.client.patch(
        org_url(org, "/climate-screening-policy"),
        json={"max_age_days": value},
        headers=api_env.headers(org),
    )
    assert response.status_code == 422


class NoDivision:
    def resolve(self, **_):
        raise AdministrativeDivisionNotFoundError("outside")


def test_location_outside_coverage_is_not_reported_as_an_outage(api_env):
    app.dependency_overrides[get_climate_data_provider] = lambda: ThinkHazardProvider(
        client=ThinkHazardClient(), division_resolver=NoDivision()
    )
    org = api_env.bank()
    # With a known emirate in the record, that emirate would be screened.
    collateral = api_env.collateral(
        org, region=None, latitude=Decimal("51.5"), longitude=Decimal("0")
    )
    response = api_env.client.post(
        org_url(org, f"/collaterals/{collateral}/climate-location-screening"),
        json={},
        headers=api_env.headers(org),
    )
    assert response.status_code == 422
    assert "outside" in response.json()["detail"].lower()


class CountingClient(ThinkHazardClient):
    def __init__(self):
        super().__init__()
        self.calls = []

    def get_all_hazards(self, division_code):
        self.calls.append(division_code)
        return [
            {"hazardtype": {"mnemonic": code}, "hazardlevel": {"mnemonic": "HIG", "title": "High"}}
            for code in ("FL", "CF", "EH")
        ]


class ByLongitude:
    def resolve(self, *, latitude, longitude):
        code = 3177 if longitude > 55 else 3173
        return AdministrativeDivision(code=code, name="X", country="UAE", admin1="X")


def test_provider_reuses_one_division_response_with_its_true_timestamp():
    client = CountingClient()
    provider = ThinkHazardProvider(client=client, division_resolver=ByLongitude())
    hazards = tuple(ClimateHazard)
    first = provider.assess_location(latitude=25.2, longitude=55.2, hazards=hazards)
    second = provider.assess_location(latitude=25.1, longitude=55.3, hazards=hazards)
    provider.assess_location(latitude=24.4, longitude=54.4, hazards=hazards)

    assert client.calls == [3177, 3173]
    assert second[0].retrieved_at == first[0].retrieved_at
    assert second[0].latitude == 25.1


def test_provider_signals_missing_coverage():
    provider = ThinkHazardProvider(
        client=CountingClient(), division_resolver=NoDivision()
    )
    with pytest.raises(ClimateDataNotCoveredError):
        provider.assess_location(
            latitude=51.5, longitude=0, hazards=(ClimateHazard.FLOOD,)
        )
