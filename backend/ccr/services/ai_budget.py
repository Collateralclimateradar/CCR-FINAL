"""A daily cap on Climate Guard AI calls, per bank, to bound the cost.

Every call to the AI provider first records an audit event, so the number of
calls a bank has made today is the number of those events since the start of the
day in the UAE. A call that fails counts too. No new table is needed, and the
count survives a restart.
"""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ccr.ai.providers.base import AIProvider, AIRequest, AIResponse
from ccr.models import AuditLog, Organization
from ccr.services.audit import record_audit_event

# Generous for real use by a bank's staff; a safety ceiling, not a target.
AI_DAILY_BUDGET = 300

_UAE_TIME = timezone(timedelta(hours=4))

AI_CALL_ACTION = "ai.requested"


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
            AuditLog.action == AI_CALL_ACTION,
            AuditLog.created_at >= _day_start(),
        )
    ) or 0


def reserve_ai_call(
    db: Session, organization_id: uuid.UUID, user_id: uuid.UUID, feature: str
) -> None:
    """Count one AI call and commit, before the call is made.

    Raises AIBudgetExceeded when the bank has no AI calls left today.
    """

    # Calls of one bank are counted one after another, so none slips through.
    db.execute(
        select(Organization.id)
        .where(Organization.id == organization_id)
        .with_for_update(key_share=True)
    )
    if ai_calls_today(db, organization_id) >= AI_DAILY_BUDGET:
        raise AIBudgetExceeded(AI_DAILY_BUDGET)
    record_audit_event(
        db, organization_id=organization_id, actor_user_id=user_id,
        action=AI_CALL_ACTION, entity_type="organization",
        entity_id=organization_id, after_data={"feature": feature},
    )
    db.commit()


class CountedAIProvider:
    """An AI provider whose every call is counted first."""

    def __init__(
        self, provider: AIProvider, db: Session,
        organization_id: uuid.UUID, user_id: uuid.UUID, feature: str,
    ):
        self._provider = provider
        self._call = (db, organization_id, user_id, feature)

    @property
    def provider_name(self) -> str:
        return self._provider.provider_name

    async def generate(self, request: AIRequest) -> AIResponse:
        reserve_ai_call(*self._call)
        return await self._provider.generate(request)
