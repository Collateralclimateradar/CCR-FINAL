"""Guidance: fixed rules find the steps, and nothing private is sent."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from ccr.models import Loan, Organization, Valuation
from ccr.services.guidance import audit_week, collateral_steps, exposure_of, loan_guidance
from tests.support import org_url
from tests.test_coverage_plan import use_model  # noqa: F401

TODAY = date(2026, 12, 24)


def value(env, collateral, amount, day=TODAY):
    env.add(Valuation(
        collateral_id=collateral, value_amount=Decimal(amount), currency="AED",
        valuation_date=day, is_synthetic=True,
    ))


def of_collateral(env, bank, item):
    with Session(env.engine) as db:
        return collateral_steps(exposure_of(db, db.get(Organization, bank), item), TODAY)


def of_loan(env, bank, loan, **changes):
    with Session(env.engine) as db:
        row = db.get(Loan, loan)
        for name, new in changes.items():
            setattr(row, name, new)
        db.flush()
        steps, _ = loan_guidance(db, db.get(Organization, bank), row, TODAY)
        db.rollback()
        return steps


def test_the_steps_of_a_collateral(api_env):
    bank = api_env.bank()
    bare = api_env.collateral(bank, latitude=None, longitude=None)
    assert of_collateral(api_env, bank, bare) == ["add_location", "add_valuation"]
    item = api_env.collateral(bank)
    value(api_env, item, "500000", TODAY - timedelta(days=366))
    assert of_collateral(api_env, bank, item) == ["screen", "renew_valuation"]
    value(api_env, item, "500000")
    api_env.allocation(bank, api_env.loan(bank), item, "600000")
    assert of_collateral(api_env, bank, item) == ["above_value", "screen"]


def test_the_reasons_to_follow_up_a_loan(api_env):
    bank = api_env.bank()
    loan = api_env.loan(bank)
    far = {"maturity_date": TODAY + timedelta(days=91)}
    assert of_loan(api_env, bank, loan, **far) == ["no_collateral"]
    item = api_env.collateral(bank)
    value(api_env, item, "500000")
    api_env.allocation(bank, loan, item, "600000")
    assert of_loan(api_env, bank, loan, **far) == ["above_value", "property_not_screened"]
    for days, step in ((90, "matures_soon"), (0, "matures_soon"), (-1, "past_maturity")):
        day = TODAY + timedelta(days=days)
        steps = of_loan(api_env, bank, loan, maturity_date=day, origination_date=date(2020, 1, 1))
        assert steps[0] == step
    assert of_loan(api_env, bank, loan, status="defaulted", **far)[0] == "defaulted"


def test_the_week_counts_each_person_and_forgets_older_events(api_env):
    bank = api_env.bank()
    headers = api_env.headers(bank)
    for reference in ("A", "B"):
        api_env.client.post(org_url(bank, "/loans"), headers=headers, json={
            "external_ref": reference, "original_amount": "10", "outstanding_balance": "10",
            "currency": "AED", "origination_date": "2025-01-01", "is_synthetic": True,
        }).raise_for_status()
    with Session(api_env.engine) as db:
        week = audit_week(db, bank)
        later = audit_week(db, bank, datetime.now(timezone.utc) + timedelta(days=8))
    assert week["count"] == 2 and week["people"][0]["count"] == 2
    assert list(week["people"][0]["actions"].values()) == [2]
    assert later == {"count": 0, "people": []}


def test_private_references_are_not_sent(api_env, use_model):  # noqa: F811
    bank = api_env.bank()
    item = api_env.collateral(bank, external_ref="COL-7", owner_reference="SECRET-1")
    loan = api_env.loan(bank, external_ref="SECRET-2", borrower_reference="SECRET-3")
    api_env.allocation(bank, loan, item, "1000")
    headers = api_env.headers(bank, "analyst")
    model = use_model("Open COL-7 first.")
    for path in (f"/collaterals/{item}", f"/loans/{loan}"):
        url = org_url(bank, f"/guidance{path}")
        assert api_env.client.get(url, headers=headers).json()["can_explain"] is True
        assert api_env.client.post(url, headers=headers).json() == {"text": "Open COL-7 first."}
    assert "SECRET" not in str(model.requests)

    use_model("It will lose 77 percent.")
    assert api_env.client.post(url, headers=headers).status_code == 502
    assert api_env.client.post(url, headers=api_env.headers(bank, "viewer")).status_code == 403


def test_people_are_named_only_after_the_answer(api_env, use_model):  # noqa: F811
    bank = api_env.bank()
    headers = api_env.headers(bank)
    item = api_env.collateral(bank)
    use_model("Fine.")
    api_env.client.post(org_url(bank, f"/guidance/collaterals/{item}"), headers=headers).raise_for_status()
    url = org_url(bank, "/guidance/audit-week")
    name = api_env.client.get(url, headers=headers).json()["people"][0]["name"]
    model = use_model("PERSON_A made 1 change.")
    assert api_env.client.post(url, headers=headers).json()["text"] == f"{name} made 1 change."
    assert name not in str(model.requests)


@pytest.mark.parametrize("problem,status", [
    ({"code": "INVALID_FIELD", "field": "latitude"}, 200),
    ({"code": "Mr. Owner Name", "field": None}, 422),
    ({"code": "INVALID_FIELD", "field": "Villa 7, owner"}, 422),
])
def test_only_kinds_of_file_problems_are_accepted(api_env, use_model, problem, status):  # noqa: F811
    use_model("Correct 3 rows.")
    bank = api_env.bank()
    answer = api_env.client.post(
        org_url(bank, "/guidance/import"), headers=api_env.headers(bank),
        json={"total_rows": 9, "valid_rows": 6, "problems": [{**problem, "severity": "error", "count": 3}]},
    )
    assert answer.status_code == status


def test_without_ai_the_steps_remain(api_env):
    bank = api_env.bank()
    url = org_url(bank, f"/guidance/collaterals/{api_env.collateral(bank)}")
    headers = api_env.headers(bank)
    body = api_env.client.get(url, headers=headers).json()
    assert body == {"steps": ["screen", "add_valuation"], "can_explain": False}
    assert api_env.client.post(url, headers=headers).status_code == 503
