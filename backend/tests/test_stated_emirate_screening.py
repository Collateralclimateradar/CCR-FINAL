"""Coordinates outside the UAE: screen by the emirate written in the record.

The result must always say so, and must never replace usable coordinates.
"""

import csv
import io
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.ai.services.climate_analysis import SYSTEM_PROMPT
from ccr.api.v1.climate_location_screening import get_climate_data_provider
from ccr.main import app
from ccr.models import AuditLog, ClimateLocationHazardResult
from ccr.services.climate_data_provider import STATED_AREA_LEVEL
from ccr.services.thinkhazard_client import ThinkHazardClient
from ccr.services.thinkhazard_provider import ThinkHazardProvider
from ccr.services.uae_emirate_resolver import UAEEmirateResolver
from ccr.services.uae_places import stated_emirate
from tests.support import org_url

SEA = {"latitude": Decimal("25.45"), "longitude": Decimal("54.9")}
LEVELS = {3177: "HIG", 3180: "LOW", 3179: "MED", 3173: "VLO"}


@pytest.fixture
def screener(api_env, monkeypatch):
    """The real provider and boundaries. Only the ThinkHazard call is replaced."""

    asked = []

    def hazards(self, code):
        asked.append(code)
        return [
            {"hazardtype": {"mnemonic": kind},
             "hazardlevel": {"mnemonic": LEVELS[code], "title": "x"}}
            for kind in ("FL", "CF", "EH")
        ]

    monkeypatch.setattr(ThinkHazardClient, "get_all_hazards", hazards)
    app.dependency_overrides[get_climate_data_provider] = lambda: ThinkHazardProvider(
        client=ThinkHazardClient(), division_resolver=UAEEmirateResolver()
    )
    org = api_env.bank()
    headers = api_env.headers(org, "analyst")

    class Screener:
        divisions = asked

        def add(self, **values):
            return api_env.collateral(org, **values)

        def request(self, method, path, **kwargs):
            return api_env.client.request(
                method, org_url(org, path), headers=headers, **kwargs
            )

        def screen(self, collateral):
            return self.request(
                "POST", f"/collaterals/{collateral}/climate-location-screening", json={}
            )

        def report(self, collateral):
            items = self.request("GET", "/collateral-climate-exposure").json()["items"]
            return next(i for i in items if i["collateral_id"] == str(collateral))

        def run(self):
            run = self.request("POST", "/climate-screening-runs", json={}).json()
            path = f"/climate-screening-runs/{run['id']}"
            done = self.request("POST", f"{path}/process").json()
            return done, self.request("GET", f"{path}/items").json()

    return Screener()


@pytest.mark.parametrize("region,country,emirate", [
    ("Dubai", "AE", "Dubai"),
    ("  dubai ", None, "Dubai"),
    ("دبي", "AE", "Dubai"),
    ("Ras Al-Khaimah", "AE", "Ras Al Khaimah"),
    ("أم القيوين", "AE", "Umm Al Quwain"),
    ("Al Ain", "AE", "Abu Dhabi"),
    ("Dubai", "OM", None),
    ("Muscat", "AE", None),
    ("Dubai or Sharjah", "AE", None),
    ("", "AE", None),
    (None, "AE", None),
])
def test_only_a_known_emirate_is_accepted(region, country, emirate):
    assert stated_emirate(region, country) == emirate


def test_the_written_emirate_is_used_and_marked_everywhere(screener, api_env):
    collateral = screener.add(region="Dubai", **SEA)
    response = screener.screen(collateral)
    assert response.status_code == 200, response.text
    assert screener.divisions == [3177]
    for result in response.json()["results"]:
        assert result["level"] == "high"
        assert result["administrative_area"] == "Dubai"
        assert result["administrative_level"] == "stated_admin1"
        # The recorded point is kept as it is, never moved.
        assert (result["latitude"], result["longitude"]) == (25.45, 54.9)

    item = screener.report(collateral)
    assert item["location_review"] == "outside_coverage"
    assert item["needs_climate_screening"] is False

    export = screener.request("GET", "/collateral-climate-exposure/export?format=csv")
    [row] = csv.DictReader(io.StringIO(export.content.decode("utf-8-sig")))
    assert row["screened_area"] == "Dubai"
    assert row["location_review"] == "outside_coverage"

    with Session(api_env.engine) as db:
        assert set(db.scalars(select(ClimateLocationHazardResult.administrative_level))) == {
            "stated_admin1"
        }
        event = db.scalars(select(AuditLog).where(
            AuditLog.action == "collateral.climate_location_screened"
        )).one()
    assert event.after_data["administrative_levels"] == ["stated_admin1"]


def test_usable_coordinates_always_win(screener):
    collateral = screener.add(region="Dubai", latitude=Decimal("25.325"), longitude=Decimal("55.385"))
    result = screener.screen(collateral).json()["results"][0]
    assert result["administrative_area"] == "Sharjah"
    assert result["administrative_level"] == "admin1"
    # The disagreement is shown, because one of the two is wrong.
    assert screener.report(collateral)["location_review"] == "emirate_mismatch"


def test_a_consistent_record_needs_no_review(screener):
    collateral = screener.add(region="دبي")
    assert screener.report(collateral)["location_review"] is None
    screener.screen(collateral)
    assert screener.report(collateral)["location_review"] is None


@pytest.mark.parametrize("values", [
    {"region": None}, {"region": "Muscat"}, {"region": "Dubai", "country_code": "OM"},
])
def test_without_a_known_emirate_it_still_fails(screener, values):
    collateral = screener.add(**{**SEA, **values})
    response = screener.screen(collateral)
    assert response.status_code == 422
    assert screener.divisions == []
    run, [item] = screener.run()
    assert run["counts"]["failed"] == 1
    assert item["reason_code"] == "OUTSIDE_COVERAGE"


def test_a_run_counts_and_marks_them(screener):
    screener.add(external_ref="GOOD")
    screener.add(external_ref="SEA", region="Dubai", **SEA)
    run, items = screener.run()
    assert run["counts"]["succeeded"] == 2
    assert run["stated_emirate_count"] == 1
    assert {i["external_ref"]: i["reason_code"] for i in items} == {
        "GOOD": None, "SEA": "STATED_EMIRATE",
    }


def test_correcting_the_emirate_asks_for_a_new_screening(screener):
    collateral = screener.add(region="Dubai", **SEA)
    screener.screen(collateral)
    screener.request("PATCH", f"/collaterals/{collateral}", json={"region": "Sharjah"})

    item = screener.report(collateral)
    assert item["needs_climate_screening"] is True
    assert item["location_changed_since_screening"] is True
    status = screener.request(
        "GET", f"/collaterals/{collateral}/climate-location-screening-status"
    ).json()
    assert status["needs_screening"] is True

    screener.run()
    item = screener.report(collateral)
    assert item["needs_climate_screening"] is False
    assert {h["administrative_area"] for h in item["hazards"]} == {"Sharjah"}
    assert {h["level"] for h in item["hazards"]} == {"low"}


def test_an_emirate_changed_during_screening_is_not_saved(screener, api_env, monkeypatch):
    collateral = screener.add(region="Dubai", **SEA)
    original = ThinkHazardProvider.assess_stated_area

    def edited_meanwhile(self, **kwargs):
        results = original(self, **kwargs)
        screener.request("PATCH", f"/collaterals/{collateral}", json={"region": "Sharjah"})
        return results

    monkeypatch.setattr(ThinkHazardProvider, "assess_stated_area", edited_meanwhile)
    assert screener.screen(collateral).status_code == 409
    with Session(api_env.engine) as db:
        assert db.scalars(select(ClimateLocationHazardResult)).all() == []


def test_an_import_warns_about_every_point_outside_the_emirates(screener):
    rows = "external_ref,property_type,country_code,region,latitude,longitude,is_synthetic\n"
    rows += "SEA,villa,AE,Dubai,25.45,54.9,true\nOK,villa,AE,Dubai,25.2,55.27,true\n"
    preview = screener.request(
        "POST", "/collaterals/import/preview", files={"file": ("a.csv", rows.encode())}
    ).json()
    assert preview["valid_rows"] == 2
    assert [(i["row_number"], i["code"]) for i in preview["issues"]] == [
        (2, "COORDINATES_OUTSIDE_COUNTRY")
    ]


def test_the_ai_explanation_knows_what_the_mark_means():
    assert f'"{STATED_AREA_LEVEL}"' in SYSTEM_PROMPT
