"""A daily cap on Climate Guard AI calls, per bank, to bound the cost.

Every AI generation records an audit event, so the number of calls a bank has
made today is the number of those events since the start of the day in the UAE.
No new table is needed, and the count survives a restart.
"""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ccr.models import AuditLog

# Generous for real use by a bank's staff; a safety ceiling, not a target.
AI_DAILY_BUDGET = 300

_UAE_TIME = timezone(timedelta(hours=4))

# The audit action of each endpoint that calls the AI provider once.
AI_CALL_ACTIONS = (
    "coverage_plan.goal_read",
    "coverage_plan.ai_memo_written",
    "daily_brief.ai_written",
    "guidance.ai_written",
)


class AIBudgetExceeded(Exception):
    """The bank has used its AI calls for the day."""

    def __init__(self, budget: int):
        self.budget = budget
        super().__init__(f"The daily limit of {budget} AI requests was reached.")


def _day_start() -> datetime:
    """Midnight in the UAE, as an aware UTC time for the query."""

    start = datetime.now(_UAE_TIME).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return start.astimezone(timezone.utc)


def ai_calls_today(db: Session, organization_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(
            AuditLog.organization_id == organization_id,
            AuditLog.action.in_(AI_CALL_ACTIONS),
            AuditLog.created_at >= _day_start(),
        )
    ) or 0


def enforce_ai_budget(db: Session, organization_id: uuid.UUID) -> None:
    """Raise AIBudgetExceeded when the bank has no AI calls left today."""

    if ai_calls_today(db, organization_id) >= AI_DAILY_BUDGET:
        raise AIBudgetExceeded(AI_DAILY_BUDGET)
