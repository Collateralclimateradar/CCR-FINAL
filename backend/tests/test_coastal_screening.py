"""Coastal levels come from the flood map. Everything else must not change."""

import csv
import io
import json
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.ai.services.climate_analysis import SYSTEM_PROMPT
from ccr.api.v1.climate_location_screening import get_climate_data_provider
from ccr.main import app
from ccr.models import AuditLog, ClimateLocationHazardResult, ClimateLocationScreening
from ccr.services import uae_climate_provider
from ccr.services.climate_data_provider import (
    ClimateHazard,
    HazardLevel,
    validate_provider_result,
)
from ccr.services.coastal_flood_map import CoastalFloodMap
from ccr.services.thinkhazard_client import (
    ThinkHazardClient,
    ThinkHazardUnavailableError,
)
from ccr.services.thinkhazard_provider import ThinkHazardProvider
from ccr.services.uae_climate_provider import UAEClimateProvider
from ccr.services.uae_emirate_resolver import THINKHAZARD_CODES, UAEEmirateResolver
from tests.support import org_url

# What ThinkHazard published for the UAE on 1 January 2027.
PUBLISHED = {
    3173: ("LOW", "LOW", "HIG", "HIG"),
    3177: ("LOW", "LOW", "HIG", "HIG"),
    3179: ("LOW", "LOW", "HIG", "HIG"),
    3180: ("LOW", "LOW", "HIG", "HIG"),
    3181: ("MED", "LOW", "MED", "HIG"),
    149626: ("LOW", "LOW", "HIG", "HIG"),
    149627: ("VLO", "VLO", "HIG", "HIG"),
}
TITLES = {"VLO": "Very low", "LOW": "Low", "MED": "Medium", "HIG": "High"}
ALL = tuple(ClimateHazard)
NOW = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)

DRY = {"latitude": Decimal("25.1972"), "longitude": Decimal("55.2744")}
DEEP = {"latitude": Decimal("25.7970"), "longitude": Decimal("55.9690")}
PALM = {"latitude": Decimal("25.1124"), "longitude": Decimal("55.1390")}


@pytest.fixture
def source(monkeypatch):
    """ThinkHazard with its published levels, and a switch to turn it off."""

    class Source:
        asked = []
        available = True

    def hazards(self, code):
        Source.asked.append(code)
        if not Source.available:
            raise ThinkHazardUnavailableError("off")
        return [
            {"hazardtype": {"mnemonic": kind},
             "hazardlevel": {"mnemonic": level, "title": TITLES[level]}}
            for kind, level in zip(("FL", "UF", "CF", "EH"), PUBLISHED[code])
        ]

    Source.asked = []
    monkeypatch.setattr(ThinkHazardClient, "get_all_hazards", hazards)
    return Source


def providers():
    parts = {"client": ThinkHazardClient(), "division_resolver": UAEEmirateResolver()}
    return ThinkHazardProvider(**parts), UAEClimateProvider(**parts)


def same_time(results):
    return [replace(result, retrieved_at=NOW) for result in results]


def country_points(step):
    for north in range(2260, 2640, step):
        for east in range(5150, 5645, step):
            yield north / 100, east / 100


def test_thinkhazard_results_are_the_same_everywhere_in_the_country(source):
    """Compare the old provider with the new one at points all over the UAE."""

    old, new = providers()
    compared, from_map, kept = set(), 0, 0
    for latitude, longitude in country_points(5):
        try:
            before = old.assess_location(latitude=latitude, longitude=longitude, hazards=ALL)
        except Exception as error:
            with pytest.raises(type(error)):
                new.assess_location(latitude=latitude, longitude=longitude, hazards=ALL)
            continue
        unrefined = new.assess_location(latitude=latitude, longitude=longitude, hazards=ALL)
        assert same_time(unrefined) == same_time(before)

        after = new.refine_to_point(unrefined, latitude=latitude, longitude=longitude)
        assert [r.hazard for r in after] == [r.hazard for r in before]
        for one, two in zip(unrefined, after):
            if one.hazard is not ClimateHazard.COASTAL:
                assert two is one
            elif two.source == "deltares":
                from_map += 1
                assert two.assessment_scope == "point"
                assert two.administrative_area == one.administrative_area
                validate_provider_result(two)
            else:
                kept += 1
                assert two is one
        compared.add(before[0].administrative_area)

    assert compared == set(THINKHAZARD_CODES)
    assert from_map > 1000 and kept > 50


def test_thinkhazard_is_asked_the_same_questions(source):
    old, new = providers()
    questions = []
    for provider in (old, new):
        source.asked = []
        for place in (DRY, DEEP, PALM, DRY):
            found = provider.assess_location(
                latitude=place["latitude"], longitude=place["longitude"], hazards=ALL
            )
            if provider is new:
                new.refine_to_point(found, **place)
        questions.append(source.asked)
    assert questions == [[3177, 3179], [3177, 3179]]


def test_only_the_coastal_result_can_change(source):
    _, new = providers()
    for hazards in ((ClimateHazard.FLOOD,), (ClimateHazard.EXTREME_HEAT,),
                    (ClimateHazard.EXTREME_HEAT, ClimateHazard.FLOOD)):
        found = new.assess_location(**DEEP, hazards=hazards)
        refined = new.refine_to_point(found, **DEEP)
        assert all(a is b for a, b in zip(found, refined)) and len(found) == len(refined)


@pytest.fixture
def screener(api_env, source):
    app.dependency_overrides[get_climate_data_provider] = lambda: providers()[1]
    org = api_env.bank()
    headers = api_env.headers(org, "analyst")

    class Screener:
        organization = org
        thinkhazard = source

        def add(self, **values):
            return api_env.collateral(org, **{"region": "Dubai", **values})

        def request(self, method, path, **kwargs):
            return api_env.client.request(method, org_url(org, path), headers=headers, **kwargs)

        def screen(self, collateral, **payload):
            return self.request(
                "POST", f"/collaterals/{collateral}/climate-location-screening", json=payload
            )

        def levels(self, collateral):
            response = self.screen(collateral)
            assert response.status_code == 200, response.text
            return {r["hazard"]: r for r in response.json()["results"]}

        def saved(self):
            with Session(api_env.engine) as db:
                return (
                    len(db.scalars(select(ClimateLocationScreening)).all()),
                    len(db.scalars(select(ClimateLocationHazardResult)).all()),
                )

    return Screener()


def test_two_places_in_one_emirate_get_their_own_coastal_level(screener):
    dry = screener.levels(screener.add(region="Ras Al Khaimah", latitude=Decimal("25.9450"), longitude=Decimal("56.1290")))
    deep = screener.levels(screener.add(region="Ras Al Khaimah", **DEEP))

    assert (dry["coastal"]["level"], dry["coastal"]["raw_category"]) == ("low", "Dry")
    assert deep["coastal"]["level"] == "very_high"
    assert deep["coastal"]["raw_category"].endswith(" m deep")
    for found in (dry, deep):
        assert found["coastal"]["source"] == "deltares"
        assert found["coastal"]["assessment_scope"] == "point"
        assert found["coastal"]["administrative_area"] == "Ras Al Khaimah"
        assert found["coastal"]["reference_url"].startswith("https://")
        for hazard, level in (("flood", "low"), ("extreme_heat", "high")):
            assert found[hazard]["source"] == "thinkhazard"
            assert found[hazard]["assessment_scope"] == "administrative_area"
            assert found[hazard]["level"] == level


def test_land_built_after_the_survey_keeps_the_emirate_level(screener):
    coastal = screener.levels(screener.add(**PALM))["coastal"]
    assert coastal["source"] == "thinkhazard"
    assert coastal["assessment_scope"] == "administrative_area"
    assert coastal["level"] == "high"


@pytest.mark.parametrize("values", [
    # Outside the UAE: the written emirate is screened.
    {"region": "Dubai", "latitude": Decimal("25.45"), "longitude": Decimal("54.9")},
    # Inside another emirate than the record says.
    {"region": "Dubai", **DEEP},
])
def test_doubtful_coordinates_get_no_point_level(screener, values):
    found = screener.levels(screener.add(**values))
    assert {r["source"] for r in found.values()} == {"thinkhazard"}
    assert found["coastal"]["level"] == "high"


@pytest.mark.parametrize("region", ["رأس الخيمة", "ras al-khaimah", None, "Somewhere"])
def test_a_matching_or_unknown_emirate_name_still_uses_the_point(screener, region):
    found = screener.levels(screener.add(region=region, **DEEP))
    assert found["coastal"]["source"] == "deltares"


def test_one_hazard_can_be_requested(screener):
    collateral = screener.add(region="Ras Al Khaimah", **DEEP)
    [only] = screener.screen(collateral, hazards=["coastal"]).json()["results"]
    assert (only["hazard"], only["source"]) == ("coastal", "deltares")
    [only] = screener.screen(collateral, hazards=["flood"]).json()["results"]
    assert (only["hazard"], only["source"]) == ("flood", "thinkhazard")


def test_an_outage_of_thinkhazard_saves_nothing(screener):
    collateral = screener.add(**DRY)
    screener.thinkhazard.available = False
    assert screener.screen(collateral).status_code == 503
    assert screener.saved() == (0, 0)


def test_a_broken_map_saves_nothing_and_is_not_hidden(screener, monkeypatch, tmp_path):
    collateral = screener.add(**DRY)
    monkeypatch.setattr(
        uae_climate_provider, "CoastalFloodMap", lambda: CoastalFloodMap(tmp_path / "missing.zip")
    )
    assert screener.screen(collateral).status_code == 503
    assert screener.saved() == (0, 0)


def test_the_audit_log_names_every_source(screener, api_env):
    screener.levels(screener.add(**DRY))
    with Session(api_env.engine) as db:
        event = db.scalars(select(AuditLog).where(
            AuditLog.action == "collateral.climate_location_screened"
        )).one()
    assert event.after_data["sources"] == ["deltares", "thinkhazard"]
    assert event.after_data["assessment_scopes"] == ["administrative_area", "point"]


def test_reports_say_what_the_coastal_level_covers(screener):
    dry, palm = screener.add(**DRY), screener.add(**PALM)
    screener.levels(dry)
    screener.levels(palm)
    items = {
        i["collateral_id"]: {h["hazard"]: h for h in i["hazards"]}
        for i in screener.request("GET", "/collateral-climate-exposure").json()["items"]
    }
    assert items[str(dry)]["coastal"]["raw_category"] == "Dry"
    assert items[str(dry)]["coastal"]["assessment_scope"] == "point"
    assert items[str(palm)]["coastal"]["assessment_scope"] == "administrative_area"

    export = screener.request("GET", "/collateral-climate-exposure/export?format=csv")
    rows = list(csv.DictReader(io.StringIO(export.content.decode("utf-8-sig"))))
    assert sorted(row["coastal_covers"] for row in rows) == ["emirate", "point"]
    assert {row["screened_area"] for row in rows} == {"Dubai"}


def test_a_portfolio_run_gives_the_same_levels_as_single_screenings(screener, api_env):
    places = [DRY, PALM, {"region": "Ras Al Khaimah", **DEEP}, {"region": "Dubai", **DEEP}]
    single = [screener.levels(screener.add(**place)) for place in places]
    again = [screener.add(**place) for place in places]
    run = screener.request("POST", "/climate-screening-runs", json={}).json()
    done = screener.request("POST", f"/climate-screening-runs/{run['id']}/process").json()
    assert done["counts"]["succeeded"] == len(places)

    with Session(api_env.engine) as db:
        for collateral, expected in zip(again, single):
            saved = db.scalars(select(ClimateLocationHazardResult).where(
                ClimateLocationHazardResult.collateral_id == collateral
            )).all()
            assert {r.hazard: (r.level, r.source, r.raw_category) for r in saved} == {
                hazard: (r["level"], r["source"], r["raw_category"])
                for hazard, r in expected.items()
            }


def test_older_screenings_stay_as_they_were(screener, api_env):
    """A screening from before the map keeps its level until a new one."""

    collateral = screener.add(**DRY)
    app.dependency_overrides[get_climate_data_provider] = lambda: providers()[0]
    assert screener.levels(collateral)["coastal"]["level"] == "high"
    app.dependency_overrides[get_climate_data_provider] = lambda: providers()[1]

    status = screener.request(
        "GET", f"/collaterals/{collateral}/climate-location-screening-status"
    ).json()
    assert status["needs_screening"] is False
    assert {r["hazard"]: r["level"] for r in status["latest_results"]}["coastal"] == "high"

    assert screener.levels(collateral)["coastal"]["level"] == "low"
    history = screener.request(
        "GET", f"/collaterals/{collateral}/climate-location-screenings"
    ).json()
    assert history["total"] == 2
    assert [
        next(r["level"] for r in item["results"] if r["hazard"] == "coastal")
        for item in history["items"]
    ] == ["low", "high"]


def test_the_real_provider_reads_the_map():
    assert isinstance(get_climate_data_provider(), UAEClimateProvider)


def test_the_model_is_told_what_a_point_level_means():
    assert '"point"' in SYSTEM_PROMPT
    assert "250 years" in SYSTEM_PROMPT
    json.dumps(SYSTEM_PROMPT)


def test_levels_of_the_map_are_known_levels():
    assert HazardLevel.UNKNOWN not in {
        found[0] for found in (
            CoastalFloodMap().find(latitude=a, longitude=b) for a, b in country_points(7)
        ) if found
    }
