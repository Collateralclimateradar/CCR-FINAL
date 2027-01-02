"""The daily brief: what the bank's staff should do today."""

import logging
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.ai.dependencies import get_optional_ai_provider
from ccr.ai.providers.base import AIProvider
from ccr.ai.services.daily_brief import (
    brief_facts,
    facts_fingerprint,
    write_narrative,
)
from ccr.api.auth_deps import EDITOR_ROLES, require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import DailyBrief, Organization, User
from ccr.services.ai_budget import reserve_ai_call
from ccr.services.audit import record_audit_event
from ccr.services.daily_brief import (
    BriefTaskNotFoundError,
    get_brief,
    hide_task,
)
from ccr.services.report_queue import report_turn

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/organizations/{organization_id}/daily-brief", tags=["daily-brief"]
)

Language = Literal["ar", "en"]
# For each bank, day and language. A failed call counts too.
MAX_AI_CALLS = 5


class BriefTaskRead(BaseModel):
    code: str
    priority: str
    count: int
    examples: list[dict]
    details: dict[str, Decimal | int | str]
    is_demo: bool


class HiddenTaskRead(BaseModel):
    code: str
    count: int
    hidden_until: date


class NarrativeRead(BaseModel):
    headline: str
    reasons: dict[str, str]
    created_at: datetime


class DailyBriefRead(BaseModel):
    brief_date: date
    collateral_count: int
    tasks: list[BriefTaskRead]
    hidden: list[HiddenTaskRead]
    changes: dict | None
    narrative: NarrativeRead | None
    # Whether asking for a narrative can succeed now.
    can_write_narrative: bool


class TaskAction(BaseModel):
    action: Literal["done", "later", "show"]


def _read(db, org, language: str, provider: AIProvider | None) -> DailyBriefRead:
    with report_turn(db):
        brief = get_brief(db, org)
    saved = brief.record.narratives.get(language, {})
    fingerprint = facts_fingerprint(brief_facts(brief))
    # A text about other facts would contradict the list below it.
    narrative = saved.get("text") if saved.get("facts") == fingerprint else None
    return DailyBriefRead(
        brief_date=brief.brief_date, collateral_count=brief.collateral_count,
        tasks=[
            BriefTaskRead.model_validate(task, from_attributes=True)
            for task in brief.tasks
        ],
        hidden=brief.hidden, changes=brief.changes, narrative=narrative,
        can_write_narrative=bool(
            provider and brief.tasks and not narrative
            and saved.get("calls", 0) < MAX_AI_CALLS
        ),
    )


@router.get("", response_model=DailyBriefRead)
def read_daily_brief(
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
    language: Language = Query("en"),
):
    return _read(db, org, language, provider)


@router.post("/narrative", response_model=DailyBriefRead)
async def write_daily_brief_narrative(
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
    language: Language = Query("en"),
):
    """Let Climate Guard AI explain the brief, once for the same facts."""

    # In a thread, so that a large portfolio does not hold up everybody else.
    current = await run_in_threadpool(_read, db, org, language, provider)
    if not current.can_write_narrative:
        return current

    brief = await run_in_threadpool(get_brief, db, org)
    facts = brief_facts(brief)

    # Count the call before it is made, so that nobody can repeat it freely.
    record = db.scalars(
        select(DailyBrief).where(DailyBrief.id == brief.record.id)
        .with_for_update().execution_options(populate_existing=True)
    ).one()
    calls = record.narratives.get(language, {}).get("calls", 0)
    if calls >= MAX_AI_CALLS:
        db.rollback()
        return current
    record.narratives = {**record.narratives, language: {"calls": calls + 1}}
    reserve_ai_call(db, org.id, user.id, "daily_brief")

    try:
        answer, model = await write_narrative(provider, facts, language)
    except Exception as exc:
        logger.warning("Daily brief narrative refused: %s", exc)
        return await run_in_threadpool(_read, db, org, language, provider)

    db.refresh(record, with_for_update=True)
    record.narratives = {
        **record.narratives,
        language: {
            "calls": record.narratives[language]["calls"],
            "facts": facts_fingerprint(facts),
            "text": {
                **answer, "created_at": datetime.now(timezone.utc).isoformat()
            },
        },
    }
    record_audit_event(
        db, organization_id=org.id, actor_user_id=user.id,
        action="daily_brief.ai_written", entity_type="daily_brief",
        entity_id=record.id,
        after_data={"language": language, "model": model, **answer},
    )
    db.commit()
    return await run_in_threadpool(_read, db, org, language, provider)


@router.post("/tasks/{code}", status_code=204)
def update_brief_task(
    code: str,
    payload: TaskAction,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    try:
        with report_turn(db):
            hide_task(
                db, org, user_id=user.id, code=code, action=payload.action
            )
    except BriefTaskNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail="This task is no longer in the brief."
        ) from exc
