"""The coverage plan: fewest loans, exact amounts, no invented number."""

import itertools
from datetime import datetime, timezone
import json
import random
import uuid
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from ccr.ai.dependencies import get_optional_ai_provider
from ccr.ai.services.coverage_plan import read_goal
from ccr.ai.services.facts import UnsupportedTextError, require_known_numbers
from ccr.main import app
from ccr.models import AuditLog, CoveragePlan
from ccr.services.coverage_plan import (
    CoveragePlanError,
    make_plan,
    standard_memo,
)
from ccr.services.mizan_demo import demo_file
from ccr.services.mizan_engine import PropertyInput, calculate
from tests.support import org_url
from tests.test_daily_brief import Model

HALF = {"kind": "reduce_pct", "value": "50"}


def item(row, amount, loan=None, emirate="Dubai", kind="villa", shock="33"):
    return {
        "row_number": row, "reference": f"P-{row}", "loan_reference": loan,
        "property_type": kind, "emirate": emirate, "shock_pct": shock,
        "loan_balance": amount,
        "result": {"uncovered_after": amount, "value_after": "0"},
    }


def plan(items, kind, value, emirates=(), property_types=()):
    return make_plan(
        SimpleNamespace(items=items), kind=kind, value=D(value),
        emirates=list(emirates), property_types=list(property_types),
    )


FIVE = [item(n, a) for n, a in enumerate(("100", "400", "0", "250", "250"), 1)]


@pytest.mark.parametrize("kind,value,rows", [
    ("reduce_pct", "40", ["P-2"]),
    ("reduce_pct", "40.01", ["P-2", "P-4"]),
    ("reduce_pct", "100", ["P-2", "P-4", "P-5", "P-1"]),
    ("reduce_amount", "400", ["P-2"]),
    ("reduce_amount", "400.01", ["P-2", "P-4"]),
    ("remaining_at_most", "350", ["P-2", "P-4"]),
    ("remaining_at_most", "0", ["P-2", "P-4", "P-5", "P-1"]),
    ("loan_count", "1", ["P-2"]),
    ("loan_count", "99", ["P-2", "P-4", "P-5", "P-1"]),
])
def test_the_goal_decides_the_loans(kind, value, rows):
    result = plan(FIVE, kind, value)
    assert [line["properties"][0] for line in result["loans"]] == rows
    assert result["covered"] == sum(line["amount"] for line in result["loans"])
    assert result["covered"] + result["uncovered_after"] == 1000


@pytest.mark.parametrize("kind,value", [
    ("remaining_at_most", "1000"), ("reduce_amount", "1000.01"),
])
def test_a_goal_without_a_plan_is_refused(kind, value):
    with pytest.raises(CoveragePlanError):
        plan(FIVE, kind, value)


def test_no_smaller_group_of_loans_reaches_the_goal():
    """Compared with every possible choice of loans."""

    pick = random.Random(7)
    for _ in range(150):
        amounts = [D(pick.randint(1, 10**6)) / 100 for _ in range(pick.randint(1, 8))]
        needed = sum(amounts) * pick.randint(1, 100) / 100
        result = plan(
            [item(n, str(a)) for n, a in enumerate(amounts)], "reduce_amount", needed
        )
        smallest = next(
            size for size in range(1, len(amounts) + 1)
            if any(sum(c) >= needed for c in itertools.combinations(amounts, size))
        )
        assert result["loan_count"] == smallest and result["covered"] >= needed


def test_one_loan_on_two_properties_is_one_loan():
    result = plan([
        item(1, "60", "L-1", shock="46"), item(2, "50", "L-1", "Sharjah", shock="6"),
        item(3, "100"),
    ], "loan_count", "1")
    (line,) = result["loans"]
    assert line["properties"] == ["P-1", "P-2"] and line["amount"] == 110
    assert line["shock_pct"] == 46 and result["uncovered_loan_count"] == 2


def test_the_selection_limits_the_plan():
    items = [item(1, "100"), item(2, "50", emirate="Ajman", kind="hotel")]
    assert plan(items, "reduce_pct", "100", ["Ajman"])["uncovered_before"] == 50
    assert plan(items, "reduce_pct", "100", (), ["villa"])["uncovered_before"] == 100
    with pytest.raises(CoveragePlanError):
        plan(items, "reduce_pct", "100", ["Ajman"], ["villa"])


@pytest.mark.parametrize("shock", ["0", "33", "46.7", "99.99"])
def test_the_extra_property_still_covers_the_loan_after_the_shock(shock):
    (line,) = plan([item(1, "390000.01", shock=shock)], "loan_count", "1")["loans"]

    def left_uncovered(value):
        return calculate([PropertyInput(1, "a", D("390000.01"), value, {"central": D(shock)})])[0].uncovered_after

    assert left_uncovered(line["property_value"]) == 0
    # And it is not more than needed: two fils less after the shock is too little.
    two_fils = D("0.02") * 100 / (100 - D(shock))
    assert left_uncovered((line["property_value"] - two_fils).quantize(D("0.01"))) > 0


def test_property_that_loses_everything_cannot_cover_a_loan():
    (line,) = plan([item(1, "5", shock="100")], "loan_count", "1")["loans"]
    assert line["property_value"] is None


# ---------- Climate Guard AI ----------

def goal(text, **answer):
    return read_goal(
        json.dumps({"understood": True, **answer}), text=text,
        emirates=["Dubai"], property_types=["villa"],
    )


@pytest.mark.parametrize("text,kind,value", [
    ("قلّل المبلغ إلى النصف بأقل عدد من العملاء", "reduce_pct", 50),
    ("قلّل ٣٠٪", "reduce_pct", 30),
    ("خفض 5 مليون", "reduce_amount", 5_000_000),
    ("leave 1,500,000 at most", "remaining_at_most", 1_500_000),
])
def test_a_clear_goal_becomes_the_form(text, kind, value):
    assert goal(text, kind=kind, value=value, emirates=["Dubai"]) == {
        "kind": kind, "value": value, "emirates": ["Dubai"], "property_types": [],
    }


@pytest.mark.parametrize("answer", [
    {"kind": "reduce_pct", "value": 40},
    {"kind": "sell_the_loans", "value": 30},
    {"kind": "reduce_pct", "value": None},
    {"kind": "reduce_pct", "value": "NaN"},
    {"kind": "reduce_pct", "value": 30, "emirates": ["Paris"]},
    {"kind": "reduce_pct", "value": 30, "understood": False},
])
def test_a_doubtful_goal_is_not_used(answer):
    assert goal("reduce by 30%", **answer) is None


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_standard_memo_has_only_numbers_of_the_plan(language):
    result = plan(FIVE, "reduce_pct", "50")
    memo = standard_memo(result, test_name="Q4", is_demo=True, language=language)
    facts = {k: str(v) if isinstance(v, D) else v for k, v in result.items() if k != "loans"}
    facts["amounts"] = [str(line["amount"]) for line in result["loans"]]
    require_known_numbers(memo, facts, ["Q4", *(line["properties"][0] for line in result["loans"])])
    with pytest.raises(UnsupportedTextError):
        require_known_numbers(memo + " 7", facts, [])


# ---------- API ----------

@pytest.fixture
def use_model():
    def use(answer):
        model = Model(answer)
        app.dependency_overrides[get_optional_ai_provider] = lambda: model
        return model

    yield use
    app.dependency_overrides.pop(get_optional_ai_provider, None)


@pytest.fixture
def demo(api_env):
    """A bank with a saved demo test, and a caller for its plan routes."""

    bank = api_env.bank()
    test = api_env.client.post(
        org_url(bank, "/mizan-tests"), headers=api_env.headers(bank),
        files={"portfolio": ("p.xlsx", demo_file("collateral"))},
        data={"hazard": "storm_surge", "is_synthetic": "true", "name": "T"},
    ).json()

    def call(method, path, body=None, role="analyst"):
        return api_env.client.request(
            method, org_url(bank, f"/mizan-tests/{test['id']}{path}"),
            headers=api_env.headers(bank, role), json=body,
        )

    return SimpleNamespace(call=call, bank=bank, test=test)


def test_half_of_the_demo_needs_two_loans(demo):
    result = demo.call("POST", "/coverage-plans/preview", HALF, "viewer").json()
    assert result["uncovered_before"] == demo.test["summary"]["totals"]["uncovered_after"]
    assert [line["properties"] for line in result["loans"]] == [["DEMO-010"], ["DEMO-018"]]
    assert result["covered"] == "12892000.00" and result["covered_pct"] == "59.63"
    assert demo.call("GET", "/coverage-plans").json() == []


@pytest.mark.parametrize("body", [
    {"kind": "reduce_pct", "value": "101"}, {"kind": "reduce_pct", "value": "0"},
    {"kind": "loan_count", "value": "1.5"}, {"kind": "reduce_amount", "value": "-1"},
    {"kind": "reduce_amount", "value": "99999999999"}, {"kind": "x", "value": "1"},
])
def test_an_impossible_goal_is_refused(demo, body):
    assert demo.call("POST", "/coverage-plans/preview", body).status_code == 422


def test_a_plan_is_drafted_edited_and_approved_once(api_env, demo):
    plan = demo.call("POST", "/coverage-plans?language=ar", HALF).json()
    path = f"/coverage-plans/{plan['id']}"
    assert "DEMO-010" in plan["memo"] and plan["approved_at"] is None
    assert plan["can_write_memo"] is False

    assert demo.call("PUT", f"{path}/memo", {"memo": "Edited"}).json()["memo"] == "Edited"
    approved = demo.call("POST", f"{path}/approve", {"memo": "Final"}).json()
    assert approved["memo"] == "Final" and approved["approved_by"]
    for method, action in (("PUT", "memo"), ("POST", "approve")):
        assert demo.call(method, f"{path}/{action}", {"memo": "x"}).status_code == 409
    assert demo.call("GET", path, role="viewer").json()["memo"] == "Final"
    assert demo.call("GET", "/coverage-plans").json()[0]["loan_count"] == 2

    log = api_env.client.get(
        org_url(demo.bank, "/audit-logs"), headers=api_env.headers(demo.bank)
    ).json()
    assert [entry["action"] for entry in log[:3]] == [
        "coverage_plan.approved", "coverage_plan.memo_updated", "coverage_plan.created",
    ]


def test_each_loan_is_reviewed_until_the_plan_is_approved(api_env, demo, use_model):
    plan = demo.call("POST", "/coverage-plans", HALF).json()
    path = f"/coverage-plans/{plan['id']}"
    assert plan["reviews"] == {}

    first = {"insurance": "no", "action": "accept_risk", "note": "Told Ms Secret"}
    demo.call("PUT", f"{path}/reviews/2", {"insurance": "yes"})
    demo.call("PUT", f"{path}/reviews/1", {**first, "action": "revalue"})
    saved = demo.call("PUT", f"{path}/reviews/1", first).json()
    empty = {"insurance": "yes", "action": None, "note": None}
    assert saved["reviews"] == {"1": first, "2": empty}
    assert saved["memo"] == plan["memo"]

    for rank, body, status in (
        ("0", first, 404), ("3", first, 404),
        ("1", {"action": "call_the_customer"}, 422),
        ("1", {"action": "accept_risk", "note": "  "}, 422),
    ):
        assert demo.call("PUT", f"{path}/reviews/{rank}", body).status_code == status
    assert demo.call("PUT", f"{path}/reviews/1", first, "viewer").status_code == 403

    # The AI gets the choices, but not the note. It may hold a name.
    model = use_model("Start with DEMO-010.")
    demo.call("POST", f"{path}/ai-memo")
    sent = str(model.requests)
    assert "accept_risk" in sent and "not_chosen" in sent and "Secret" not in sent

    demo.call("POST", f"{path}/approve", {"memo": "Final"})
    assert demo.call("PUT", f"{path}/reviews/2", first).status_code == 409
    assert demo.call("GET", path).json()["reviews"] == saved["reviews"]
    log = api_env.client.get(
        org_url(demo.bank, "/audit-logs"), headers=api_env.headers(demo.bank)
    ).json()
    # After it: the AI was asked, the memo was written, the plan was approved.
    assert log[3]["action"] == "coverage_plan.loan_reviewed"
    assert "Secret" not in str(log)


@pytest.mark.parametrize("language,words", [
    ("ar", ["ليست مطالبة", "التأمين", "احتمال تعثر", "سيناريو افتراضي"]),
    ("en", ["not a demand", "insurance", "to default", "hypothetical"]),
])
def test_the_memo_asks_for_a_review_and_not_for_money(language, words):
    memo = standard_memo(
        plan(FIVE, "reduce_pct", "50"), test_name="T", is_demo=False, language=language
    )
    assert all(word in memo for word in words)
    assert "المطلوب" not in memo and "Amount needed" not in memo


def test_a_viewer_cannot_write_and_unknown_plans_are_not_found(demo):
    plan = demo.call("POST", "/coverage-plans", HALF).json()
    path = f"/coverage-plans/{plan['id']}"
    memo = {"memo": "x"}
    for method, target, body in (
        ("POST", "/coverage-plans", HALF), ("PUT", f"{path}/memo", memo),
        ("POST", f"{path}/approve", memo), ("POST", f"{path}/ai-memo", None),
        ("POST", "/coverage-goal", {"text": "half of it"}),
    ):
        assert demo.call(method, target, body, "viewer").status_code == 403
    assert demo.call("GET", f"/coverage-plans/{uuid.uuid4()}").status_code == 404


def test_the_ai_memo_is_checked_and_counted(api_env, demo, use_model):
    plan = demo.call("POST", "/coverage-plans", HALF).json()
    path = f"/coverage-plans/{plan['id']}"

    model = use_model("Start with DEMO-010. It needs AED 7,600,000.00.")
    written = demo.call("POST", f"{path}/ai-memo")
    assert written.json()["memo"].startswith("Start with DEMO-010")
    # Property references are sent. Loan references are not.
    assert "DEMO-010" in str(model.requests) and "LN-" not in str(model.requests)

    model = use_model("The bank will lose AED 9,999,999.")
    for _ in range(4):
        assert demo.call("POST", f"{path}/ai-memo").status_code == 502
    assert demo.call("POST", f"{path}/ai-memo").status_code == 409
    assert len(model.requests) == 4
    kept = demo.call("GET", path).json()
    assert kept["memo"].startswith("Start with DEMO-010")
    assert kept["can_write_memo"] is False


def test_an_approval_during_the_ai_call_wins(api_env, demo, use_model):
    plan = demo.call("POST", "/coverage-plans", HALF).json()
    path = f"/coverage-plans/{plan['id']}"

    def approve_meanwhile(_facts):
        with Session(api_env.engine) as db:
            row = db.get(CoveragePlan, uuid.UUID(plan["id"]))
            row.approved_at, row.approved_by_user_id = row.created_at, row.created_by_user_id
            db.commit()
        return "Start with DEMO-010."

    use_model(approve_meanwhile)
    assert demo.call("POST", f"{path}/ai-memo").status_code == 409
    assert demo.call("GET", path).json()["memo"] == plan["memo"]


def test_a_written_goal_is_read_or_refused(demo, use_model):
    ask = {"text": "قلّل المبلغ للنصف في دبي"}
    assert demo.call("POST", "/coverage-goal", ask).status_code == 503
    answer = {"understood": True, "kind": "reduce_pct", "value": 50, "emirates": ["Dubai"]}
    use_model(json.dumps(answer))
    assert demo.call("POST", "/coverage-goal", ask).json()["goal"]["emirates"] == ["Dubai"]
    for bad in ("I cannot", '{"understood": false}', json.dumps({**answer, "value": 500})):
        use_model(bad)
        assert demo.call("POST", "/coverage-goal", ask).json() == {"goal": None}


def test_the_page_knows_if_a_written_goal_can_be_read(demo, use_model):
    """Without an AI key, the button would only show an error."""

    assert demo.call("GET", "").json()["can_read_goal"] is False
    use_model("{}")
    assert demo.call("GET", "").json()["can_read_goal"] is True


def test_the_brief_leads_to_the_newest_plan(api_env, demo):
    def details():
        brief = api_env.client.get(
            org_url(demo.bank, "/daily-brief"), headers=api_env.headers(demo.bank)
        ).json()
        return next(t for t in brief["tasks"] if t["code"] == "loans_not_covered")["details"]

    assert details()["plan_id"] == ""
    plan = demo.call("POST", "/coverage-plans", HALF).json()
    assert details()["plan_id"] == plan["id"]


def test_the_daily_ai_budget_blocks_a_goal_read_without_calling_the_model(
    api_env, demo, use_model, monkeypatch
):
    from ccr.services import ai_budget

    monkeypatch.setattr(ai_budget, "AI_DAILY_BUDGET", 1)
    api_env.add(AuditLog(
        organization_id=demo.bank, actor_user_id=None,
        action=ai_budget.AI_CALL_ACTION, entity_type="organization",
        entity_id=str(demo.bank), created_at=datetime.now(timezone.utc),
    ))
    model = use_model(lambda facts: '{"understood": true, "kind": "reduce_pct", "value": 50}')
    response = demo.call("POST", "/coverage-goal", {"text": "half of it"})
    assert response.status_code == 429
    assert model.requests == []
