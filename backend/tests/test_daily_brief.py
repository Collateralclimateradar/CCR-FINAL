"""The daily brief: right tasks, nothing hidden for good, no invented number."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.ai.dependencies import get_optional_ai_provider
from ccr.ai.providers.base import AIResponse
from ccr.ai.services.daily_brief import read_answer
from ccr.ai.services.facts import UnsupportedTextError
from ccr.main import app
from ccr.models import DailyBrief, HiddenBriefTask, Organization, Valuation
from ccr.services.daily_brief import get_brief, hide_task
from ccr.services.mizan_demo import demo_file
from tests.support import org_url

TODAY = date(2026, 12, 24)


class Model:
    provider_name = "test"

    def __init__(self, answer):
        self.answer, self.requests = answer, []

    async def generate(self, request):
        self.requests.append(request)
        facts = json.loads(request.messages[-1].content)
        content = self.answer(facts) if callable(self.answer) else self.answer
        return AIResponse(content=content, provider="test", model="test-1")


@pytest.fixture
def use_model(monkeypatch):
    monkeypatch.setattr("ccr.api.v1.daily_brief.MAX_AI_CALLS", 2)

    def use(answer):
        model = Model(answer)
        app.dependency_overrides[get_optional_ai_provider] = lambda: model
        return model

    yield use
    app.dependency_overrides.pop(get_optional_ai_provider, None)


def brief_of(env, bank, today=TODAY):
    with Session(env.engine, expire_on_commit=False) as db:
        return get_brief(db, db.get(Organization, bank), today)


def tasks_of(env, bank, today=TODAY):
    return {task.code: task for task in brief_of(env, bank, today).tasks}


def pledge(env, bank, value, amount, valued=TODAY, **collateral):
    """A collateral with a loan and, if value is given, a valuation."""

    item = env.collateral(bank, **collateral)
    loan = env.loan(bank)
    env.allocation(bank, loan, item, amount)
    if value:
        env.add(Valuation(
            collateral_id=item, value_amount=Decimal(value), currency="AED",
            valuation_date=valued, is_synthetic=True,
        ))
    return item


def test_an_empty_bank_has_no_tasks(api_env):
    brief = brief_of(api_env, api_env.bank())
    assert brief.tasks == [] and brief.changes is None


def test_each_problem_is_found_and_counted(api_env):
    bank = api_env.bank()
    pledge(api_env, bank, "500000", "600000", external_ref="ABOVE")
    pledge(api_env, bank, "900000", "600000", external_ref="FINE")
    pledge(api_env, bank, "900000", "600000", TODAY - timedelta(days=366), external_ref="OLD")
    pledge(api_env, bank, None, "600000", external_ref="NO-VALUE", latitude=None, longitude=None)
    api_env.loan(bank, external_ref="ALONE")

    tasks = tasks_of(api_env, bank)
    found = {code: [e.get("reference") or e["loan_reference"] for e in t.examples] for code, t in tasks.items()}
    assert found["loan_above_value"] == ["ABOVE"]
    assert sorted(found["valuation_needed"]) == ["NO-VALUE", "OLD"]
    assert found["location_missing"] == ["NO-VALUE"]
    assert tasks["screening_needed"].count == 3
    assert found["loans_without_collateral"] == ["ALONE"]
    assert list(tasks) == [
        "loan_above_value", "screening_needed", "location_missing",
        "valuation_needed", "loans_without_collateral", "stress_test_due",
    ]


def test_another_bank_is_never_counted(api_env):
    pledge(api_env, api_env.bank(), "1", "600000")
    assert tasks_of(api_env, api_env.bank()) == {}


def test_uncovered_loans_come_from_the_latest_stress_test(api_env):
    bank = api_env.bank()
    created = api_env.client.post(
        org_url(bank, "/mizan-tests"), headers=api_env.headers(bank),
        files={"portfolio": ("p.xlsx", demo_file("collateral"))},
        data={"hazard": "storm_surge", "is_synthetic": "true", "name": "T"},
    ).json()
    task = tasks_of(api_env, bank)["loans_not_covered"]
    total = Decimal(created["summary"]["totals"]["uncovered_after"])
    assert task.details["amount"] == total
    assert task.is_demo is True
    # The hotel and the warehouse: 7,600,000 + 5,292,000.
    assert task.details["first_loans"] == 2
    assert task.details["first_loans_pct"] == int(Decimal(12_892_000) * 100 / total) == 59
    # One loan on two properties is one loan.
    assert task.count == len({key for key in task.keys})


def test_a_task_put_aside_returns_by_itself(api_env):
    bank = api_env.bank()
    user = api_env.user(bank).id
    pledge(api_env, bank, "500000", "600000")

    def hide(action):
        with Session(api_env.engine) as db:
            hide_task(db, db.get(Organization, bank), user_id=user,
                      code="loan_above_value", action=action, today=TODAY)

    def shown(days):
        return "loan_above_value" in tasks_of(api_env, bank, TODAY + timedelta(days=days))

    hide("done")
    assert [shown(0), shown(1)] == [False, True]
    hide("later")
    assert [shown(0), shown(6), shown(7)] == [False, False, True]
    hide("show")
    assert shown(0)
    hide("later")
    pledge(api_env, bank, "500000", "600000")
    assert shown(0), "a new record must bring the task back"


def test_the_brief_tells_what_changed_since_the_last_one(api_env):
    bank = api_env.bank()
    pledge(api_env, bank, "500000", "600000")
    brief_of(api_env, bank, TODAY - timedelta(days=3))
    pledge(api_env, bank, "500000", "600000")
    pledge(api_env, bank, "500000", "600000")
    changes = brief_of(api_env, bank).changes
    assert changes["since"] == TODAY - timedelta(days=3)
    assert {"code": "loan_above_value", "added": 2, "removed": 0} in changes["lines"]


# ---------- Climate Guard AI ----------

FACTS = {
    "collateral_count": 40,
    "tasks": [{
        "code": "loan_above_value", "records": 3, "amount": "1250000.50",
        "first_records": [{"reference": "COL-77"}],
    }],
    "changes_since_last_brief": [],
}


def answer(headline, **reasons):
    return json.dumps({"headline": headline, "reasons": reasons}, ensure_ascii=False)


@pytest.mark.parametrize("text", [
    "Start with 3 loans of AED 1,250,000.50. Open COL-77.",
    "ابدأ بـ٣ قروض من ٤٠ ضمانًا.",
    "Start with the loans.",
])
def test_a_true_answer_is_accepted(text):
    assert read_answer(answer(text, loan_above_value=text), FACTS)["headline"] == text


@pytest.mark.parametrize("content", [
    answer("Start with 4 loans."),
    answer("ابدأ بـ٧٧ قرضًا."),
    answer("Fine.", loan_above_value="It will lose 25% soon."),
    answer("Open COL-78."),
    answer("Fine.", another_task="Do this."),
    answer(""),
    answer("x" * 401),
    "Start with the loans.", "[]", '{"headline": 5}',
    '{"headline": "Fine.", "reasons": ["a"]}',
])
def test_an_invented_or_malformed_answer_is_refused(content):
    with pytest.raises(UnsupportedTextError):
        read_answer(content, FACTS)


def test_the_model_writes_once_for_the_same_facts(api_env, use_model):
    model = use_model(answer("Start with the loan."))
    bank = api_env.bank()
    pledge(api_env, bank, "500000", "600000", owner_reference="OWNER-SECRET")
    api_env.loan(bank, external_ref="LOAN-SECRET")
    headers = api_env.headers(bank, "analyst")
    url, post = org_url(bank, "/daily-brief"), api_env.client.post
    assert api_env.client.get(url, headers=headers).json()["can_write_narrative"] is True

    for _ in range(2):
        body = post(f"{url}/narrative", headers=headers).json()
        assert body["narrative"]["headline"] == "Start with the loan."
        assert body["can_write_narrative"] is False
    assert len(model.requests) == 1
    assert "SECRET" not in str(model.requests)

    # New facts: the old text is not shown beside them, and one more call is left.
    pledge(api_env, bank, "500000", "600000")
    assert api_env.client.get(url, headers=headers).json()["narrative"] is None
    assert post(f"{url}/narrative", headers=headers).json()["narrative"]
    pledge(api_env, bank, "500000", "600000")
    body = post(f"{url}/narrative", headers=headers).json()
    assert body["narrative"] is None and body["can_write_narrative"] is False
    assert len(model.requests) == 2


def test_a_refused_answer_leaves_the_tasks(api_env, use_model):
    model = use_model(answer("You will lose 987654 dirhams."))
    bank = api_env.bank()
    pledge(api_env, bank, "500000", "600000")
    headers = api_env.headers(bank)
    for _ in range(4):
        body = api_env.client.post(org_url(bank, "/daily-brief/narrative"), headers=headers)
        assert body.status_code == 200
        assert body.json()["narrative"] is None and body.json()["tasks"]
    assert len(model.requests) == 2


def test_roles_and_the_audit_log(api_env):
    bank = api_env.bank()
    pledge(api_env, bank, "500000", "600000")
    url = org_url(bank, "/daily-brief")
    viewer, analyst = (api_env.headers(bank, r) for r in ("viewer", "analyst"))
    post = api_env.client.post
    assert api_env.client.get(url, headers=viewer).status_code == 200
    assert post(f"{url}/narrative", headers=viewer).status_code == 403
    done = {"json": {"action": "done"}}
    assert post(f"{url}/tasks/loan_above_value", headers=viewer, **done).status_code == 403
    assert post(f"{url}/tasks/location_review", headers=analyst, **done).status_code == 404
    assert post(f"{url}/tasks/loan_above_value", headers=analyst, **done).status_code == 204
    body = api_env.client.get(url, headers=viewer).json()
    assert [task["code"] for task in body["hidden"]] == ["loan_above_value"]
    log = api_env.client.get(org_url(bank, "/audit-logs"), headers=analyst).json()
    assert log[0]["action"] == "brief_task.updated"


def test_one_record_per_bank_and_day(api_env):
    bank = api_env.bank()
    pledge(api_env, bank, "500000", "600000")
    for _ in range(3):
        brief_of(api_env, bank)
    with Session(api_env.engine) as db:
        assert len(db.scalars(select(DailyBrief)).all()) == 1
        assert db.scalars(select(HiddenBriefTask)).all() == []
