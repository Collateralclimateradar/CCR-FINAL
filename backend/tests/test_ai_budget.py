"""A daily cap on Climate Guard AI calls, per bank, bounds the cost."""

from datetime import datetime, timedelta, timezone

import pytest

from ccr.models import AuditLog
from ccr.services import ai_budget
from ccr.services.ai_budget import (
    AI_CALL_ACTIONS,
    AIBudgetExceeded,
    ai_calls_today,
    enforce_ai_budget,
)
from tests.support import ApiEnv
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
    for action in AI_CALL_ACTIONS:
        api_env.add(_log(bank, action, now))
    # A non-AI action, another bank, and an old call must not count.
    api_env.add(_log(bank, "coverage_plan.approved", now))
    api_env.add(_log(other, AI_CALL_ACTIONS[0], now))
    api_env.add(_log(bank, AI_CALL_ACTIONS[0], now - timedelta(days=2)))

    with _session(api_env) as db:
        assert ai_calls_today(db, bank) == len(AI_CALL_ACTIONS)


def test_the_budget_blocks_only_once_it_is_reached(api_env, monkeypatch):
    monkeypatch.setattr(ai_budget, "AI_DAILY_BUDGET", 3)
    bank = api_env.bank()
    now = datetime.now(timezone.utc)
    for _ in range(2):
        api_env.add(_log(bank, "guidance.ai_written", now))

    with _session(api_env) as db:
        enforce_ai_budget(db, bank)  # 2 < 3: allowed

    api_env.add(_log(bank, "guidance.ai_written", now))
    with _session(api_env) as db, pytest.raises(AIBudgetExceeded):
        enforce_ai_budget(db, bank)
