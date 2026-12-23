"""Bulk screening runs account for every collateral, whatever goes wrong."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import ccr.services.climate_screening_runs as runs_service
from ccr.api.v1.climate_location_screening import get_climate_data_provider
from ccr.main import app
from ccr.models import (
    AuditLog,
    ClimateLocationScreening,
    ClimateScreeningRunItem,
    Collateral,
)
from ccr.services.climate_data_provider import (
    ClimateDataNotCoveredError,
    ClimateDataUnavailableError,
    ClimateDataValidationError,
    ClimateHazardResult,
    HazardLevel,
)
from tests.support import org_url


class ScriptedProvider:
    """Returns valid results unless an error is scripted for a latitude."""

    name = "scripted"

    def __init__(self):
        self.errors = {}
        self.outage = False
        self.calls = 0
        self.before = None

    def assess_location(self, *, latitude, longitude, hazards):
        self.calls += 1
        if self.before:
            self.before()
        if self.outage:
            raise ClimateDataUnavailableError("down")
        if latitude in self.errors:
            raise self.errors[latitude]
        return [
            ClimateHazardResult(
                source=self.name,
                hazard=hazard,
                level=HazardLevel.LOW,
                retrieved_at=datetime.now(timezone.utc),
                latitude=latitude,
                longitude=longitude,
            )
            for hazard in hazards
        ]


class RunEnv:
    def __init__(self, env):
        self.env = env
        self.org = env.bank()
        self.headers = env.headers(self.org, "analyst")
        self.provider = ScriptedProvider()
        app.dependency_overrides[get_climate_data_provider] = lambda: self.provider

    def call(self, method, path="", **kwargs):
        kwargs.setdefault("headers", self.headers)
        return self.env.client.request(
            method, org_url(self.org, f"/climate-screening-runs{path}"), **kwargs
        )

    def start(self, scope="needing"):
        response = self.call("POST", json={"scope": scope})
        assert response.status_code == 201, response.text
        return response.json()

    def process(self, run, limit=25):
        response = self.call("POST", f"/{run['id']}/process", params={"limit": limit})
        assert response.status_code == 200, response.text
        return response.json()

    def items(self, run):
        return self.call("GET", f"/{run['id']}/items").json()


@pytest.fixture
def runs(api_env):
    return RunEnv(api_env)


def test_run_screens_every_eligible_collateral_across_batches(runs):
    for index in range(7):
        runs.env.collateral(runs.org, external_ref=f"C{index}")
    runs.env.collateral(runs.org, is_archived=True)
    runs.env.collateral(runs.env.bank())

    run = runs.start()
    assert run["counts"] == {
        "pending": 7, "processing": 0, "succeeded": 0, "failed": 0, "skipped": 0,
    }
    states = [runs.process(run, limit=3) for _ in range(3)]
    assert [s["counts"]["succeeded"] for s in states] == [3, 6, 7]
    assert [s["status"] for s in states] == ["active", "active", "completed"]
    assert states[-1]["completed_at"] is not None

    with Session(runs.env.engine) as db:
        assert db.scalar(select(func.count(ClimateLocationScreening.id))) == 7
    assert all(item["screening_id"] for item in runs.items(run))


def test_missing_coordinates_are_recorded_not_silently_dropped(runs):
    runs.env.collateral(runs.org, external_ref="NOWHERE", latitude=None, longitude=None)
    runs.env.collateral(runs.org)
    run = runs.process(runs.start())
    assert run["status"] == "completed"
    assert run["counts"]["skipped"] == 1
    skipped = [i for i in runs.items(run) if i["status"] == "skipped"]
    assert (skipped[0]["external_ref"], skipped[0]["reason_code"]) == (
        "NOWHERE", "MISSING_COORDINATES",
    )


def test_one_bad_record_does_not_stop_the_others(runs):
    problems = {
        10.0: (ClimateDataNotCoveredError("x"), "OUTSIDE_COVERAGE"),
        11.0: (ClimateDataValidationError("x"), "INVALID_PROVIDER_DATA"),
        12.0: (RuntimeError("secret detail"), "INTERNAL_ERROR"),
    }
    for latitude, (error, _) in problems.items():
        runs.provider.errors[latitude] = error
        runs.env.collateral(runs.org, external_ref=f"BAD-{latitude}", latitude=Decimal(latitude))
    for _ in range(3):
        runs.env.collateral(runs.org)

    run = runs.process(runs.start())
    assert run["status"] == "completed"
    assert run["counts"]["succeeded"] == 3
    assert {i["external_ref"]: i["reason_code"] for i in runs.items(run) if i["status"] == "failed"} == {
        f"BAD-{latitude}": code for latitude, (_, code) in problems.items()
    }
    assert "secret" not in str(runs.items(run))


def test_provider_outage_pauses_the_run_and_it_can_resume(runs):
    for _ in range(5):
        runs.env.collateral(runs.org)
    run = runs.start()
    runs.provider.outage = True
    paused = runs.process(run)
    assert paused["provider_unavailable"] is True
    assert paused["status"] == "active"
    assert paused["counts"]["pending"] == 5
    assert runs.provider.calls == 2

    runs.provider.outage = False
    done = runs.process(run)
    assert done["provider_unavailable"] is False
    assert done["counts"]["succeeded"] == 5


def test_repeated_outage_eventually_fails_and_can_be_retried(runs):
    runs.env.collateral(runs.org)
    run = runs.start()
    runs.provider.outage = True
    for _ in range(3):
        state = runs.process(run)
    assert state["status"] == "completed"
    assert runs.items(run)[0]["reason_code"] == "PROVIDER_UNAVAILABLE"

    runs.provider.outage = False
    retried = runs.call("POST", f"/{run['id']}/retry")
    assert retried.status_code == 200, retried.text
    assert retried.json()["counts"]["pending"] == 1
    assert runs.process(run)["counts"]["succeeded"] == 1


def test_retry_leaves_permanent_failures_alone(runs):
    runs.provider.errors[10.0] = ClimateDataNotCoveredError("x")
    runs.env.collateral(runs.org, latitude=Decimal("10"))
    run = runs.process(runs.start())
    assert runs.call("POST", f"/{run['id']}/retry").status_code == 409


def test_needing_scope_skips_complete_and_includes_partial_screenings(runs):
    done = runs.env.collateral(runs.org, external_ref="DONE")
    partial = runs.env.collateral(runs.org, external_ref="PARTIAL")
    for collateral, body in ((done, {}), (partial, {"hazards": ["flood"]})):
        response = runs.env.client.post(
            org_url(runs.org, f"/collaterals/{collateral}/climate-location-screening"),
            json=body, headers=runs.headers,
        )
        assert response.status_code == 200, response.text

    run = runs.start()
    assert [i["external_ref"] for i in runs.items(run)] == ["PARTIAL"]
    runs.process(run)
    assert runs.call("POST", json={"scope": "needing"}).status_code == 422
    assert runs.start("all")["total_count"] == 2


def test_only_one_run_can_be_active(runs):
    runs.env.collateral(runs.org)
    run = runs.start()
    assert runs.call("POST", json={"scope": "all"}).status_code == 409
    assert runs.call("POST", f"/{run['id']}/cancel").json()["status"] == "cancelled"
    assert runs.call("POST", f"/{run['id']}/process").status_code == 409
    runs.start()


def test_abandoned_items_are_picked_up_again(runs):
    runs.env.collateral(runs.org)
    run = runs.start()
    with Session(runs.env.engine) as db:
        item = db.scalars(select(ClimateScreeningRunItem)).one()
        item.status = "processing"
        item.claimed_at = datetime.now(timezone.utc)
        db.commit()
    assert runs.process(run)["counts"]["processing"] == 1

    with Session(runs.env.engine) as db:
        item = db.scalars(select(ClimateScreeningRunItem)).one()
        item.claimed_at = datetime.now(timezone.utc) - runs_service.CLAIM_TIMEOUT - timedelta(seconds=1)
        db.commit()
    assert runs.process(run)["status"] == "completed"


def test_location_change_during_screening_is_not_saved(runs):
    collateral = runs.env.collateral(runs.org)

    def move():
        with Session(runs.env.engine) as db:
            db.get(Collateral, collateral).latitude = Decimal("24.0")
            db.commit()

    runs.provider.before = move
    run = runs.process(runs.start())
    assert runs.items(run)[0]["reason_code"] == "LOCATION_CHANGED"
    with Session(runs.env.engine) as db:
        assert db.scalar(select(func.count(ClimateLocationScreening.id))) == 0


def test_archived_during_run_is_skipped(runs):
    collateral = runs.env.collateral(runs.org)
    run = runs.start()
    with Session(runs.env.engine) as db:
        db.get(Collateral, collateral).is_archived = True
        db.commit()
    assert runs.process(run)["counts"]["skipped"] == 1
    assert runs.items(run)[0]["reason_code"] == "COLLATERAL_NOT_ACTIVE"


def test_time_budget_returns_unstarted_items_to_the_queue(runs, monkeypatch):
    for _ in range(3):
        runs.env.collateral(runs.org)
    run = runs.start()
    monkeypatch.setattr(runs_service, "BATCH_TIME_BUDGET_SECONDS", 0)
    counts = runs.process(run)["counts"]
    assert (counts["succeeded"], counts["pending"]) == (1, 2)


def test_run_is_audited_and_screenings_reference_it(runs):
    runs.env.collateral(runs.org)
    run = runs.process(runs.start())
    with Session(runs.env.engine) as db:
        events = {e.action: e for e in db.scalars(select(AuditLog))}
    assert set(events) == {
        "climate_screening_run.started",
        "collateral.climate_location_screened",
        "climate_screening_run.completed",
    }
    assert events["collateral.climate_location_screened"].after_data["run_id"] == run["id"]


def test_runs_are_isolated_and_role_protected(runs):
    runs.env.collateral(runs.org)
    run = runs.start()
    viewer = runs.env.headers(runs.org, "viewer")
    assert runs.call("GET", headers=viewer).status_code == 200
    assert runs.call("POST", json={}, headers=viewer).status_code == 403
    assert runs.call("POST", f"/{run['id']}/process", headers=viewer).status_code == 403

    other = runs.env.bank()
    response = runs.env.client.get(
        org_url(other, f"/climate-screening-runs/{run['id']}"),
        headers=runs.env.headers(other),
    )
    assert response.status_code == 404
