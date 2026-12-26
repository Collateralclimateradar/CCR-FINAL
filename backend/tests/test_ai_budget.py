"""A daily cap on Climate Guard AI calls, per bank, bounds the cost."""

from datetime import datetime, timedelta, timezone

import pytest

from ccr.ai.dependencies import get_optional_ai_provider
from ccr.main import app
from ccr.models import AuditLog
from ccr.services import ai_budget
from ccr.services.ai_budget import (
    AI_CALL_ACTION,
    AIBudgetExceeded,
    ai_calls_today,
    reserve_ai_call,
)
from tests.support import org_url
from sqlalchemy.orm import Session


def _session(env):
    return Session(env.engine, expire_on_commit=False)


def _log(org_id, action, created_at):
    return AuditLog(
        organization_id=org_id, actor_user_id=None, action=action,
        entity_type="organization", entity_id=str(org_id), created_at=created_at,
    )


def test_only_this_bank_todays_ai_calls_are_counted(api_env):
    bank = api_env.bank()
    other = api_env.bank()
    now = datetime.now(timezone.utc)
    for _ in range(4):
        api_env.add(_log(bank, AI_CALL_ACTION, now))
    # A non-AI action, another bank, and an old call must not count.
    api_env.add(_log(bank, "coverage_plan.approved", now))
    api_env.add(_log(other, AI_CALL_ACTION, now))
    api_env.add(_log(bank, AI_CALL_ACTION, now - timedelta(days=2)))

    with _session(api_env) as db:
        assert ai_calls_today(db, bank) == 4


def test_the_budget_blocks_only_once_it_is_reached(api_env, monkeypatch):
    monkeypatch.setattr(ai_budget, "AI_DAILY_BUDGET", 3)
    bank = api_env.bank()
    user = api_env.user(bank).id
    now = datetime.now(timezone.utc)
    for _ in range(2):
        api_env.add(_log(bank, AI_CALL_ACTION, now))

    with _session(api_env) as db:
        reserve_ai_call(db, bank, user, "guidance")  # 2 < 3: allowed

    with _session(api_env) as db, pytest.raises(AIBudgetExceeded):
        reserve_ai_call(db, bank, user, "guidance")
    with _session(api_env) as db:
        assert ai_calls_today(db, bank) == 3


class NoAnswer:
    provider_name = "test"
    calls = 0

    async def generate(self, request):
        self.calls += 1
        raise RuntimeError("no answer")


def _used(env, bank):
    with _session(env) as db:
        return ai_calls_today(db, bank)


def test_a_failed_explanation_counts(api_env, monkeypatch):
    monkeypatch.setattr(ai_budget, "AI_DAILY_BUDGET", 2)
    model = NoAnswer()
    app.dependency_overrides[get_optional_ai_provider] = lambda: model
    bank = api_env.bank()
    item = api_env.collateral(bank)
    codes = [
        api_env.client.post(
            org_url(bank, f"/guidance/collaterals/{item}"),
            headers=api_env.headers(bank),
        ).status_code
        for _ in range(3)
    ]
    assert codes == [502, 502, 429]
    assert model.calls == 2


def test_a_failed_brief_and_memo_count(api_env):
    app.dependency_overrides[get_optional_ai_provider] = lambda: NoAnswer()
    bank = api_env.bank()
    headers = api_env.headers(bank)
    api_env.collateral(bank)
    response = api_env.client.post(org_url(bank, "/daily-brief/narrative"), headers=headers)
    assert response.status_code == 200
    assert _used(api_env, bank) == 1

    demo = api_env.client.get(org_url(bank, "/mizan-tests/demo-files/collateral"), headers=headers)
    test = api_env.client.post(
        org_url(bank, "/mizan-tests"), headers=headers,
        data={"name": "Demo", "hazard": "storm_surge", "is_synthetic": "true"},
        files={"portfolio": ("demo.xlsx", demo.content)},
    ).json()
    plans = org_url(bank, f"/mizan-tests/{test['id']}/coverage-plans")
    plan = api_env.client.post(
        plans, headers=headers, json={"kind": "reduce_pct", "value": 50}
    ).json()
    memo = api_env.client.post(f"{plans}/{plan['id']}/ai-memo", headers=headers)
    assert memo.status_code == 502
    assert _used(api_env, bank) == 2
