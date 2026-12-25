"""Coverage plans: which uncovered loans to review first."""

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.ai.dependencies import get_optional_ai_provider
from ccr.ai.providers.base import AIProvider
from ccr.ai.services.coverage_plan import (
    MAX_MEMO,
    memo_facts,
    understand_goal,
    write_memo,
)
from ccr.ai.services.facts import UnsupportedTextError
from ccr.api.auth_deps import EDITOR_ROLES, require_demo_data, require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.api.v1.mizan_tests import _get as get_test
from ccr.db.session import get_db
from ccr.models import CoveragePlan, MizanTest, Organization, User
from ccr.services.ai_budget import enforce_ai_budget
from ccr.services.audit import record_audit_event
from ccr.services.coverage_plan import (
    CoveragePlanError,
    make_plan,
    standard_memo,
)
from ccr.services.mizan_tests import _plain, is_unchanged

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/organizations/{organization_id}/mizan-tests/{test_id}",
    tags=["coverage-plans"],
)

Language = Literal["ar", "en"]
Name = Annotated[str, StringConstraints(max_length=120)]
Memo = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MEMO)
]
MAX_AI_CALLS = 5


class Goal(BaseModel):
    kind: Literal["reduce_pct", "reduce_amount", "remaining_at_most", "loan_count"]
    value: Decimal = Field(ge=0, max_digits=20, decimal_places=2)
    emirates: list[Name] = Field(default_factory=list, max_length=20)
    property_types: list[Name] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def check_value(self):
        if self.kind != "remaining_at_most" and self.value <= 0:
            raise ValueError("The goal must be more than zero.")
        if self.kind == "reduce_pct" and self.value > 100:
            raise ValueError("The percentage cannot be more than 100.")
        if self.kind == "loan_count" and self.value != int(self.value):
            raise ValueError("The number of loans must be a whole number.")
        return self


class GoalText(BaseModel):
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)
    ]


class GoalRead(BaseModel):
    # None: the goal was not clear.
    goal: Goal | None


class MemoUpdate(BaseModel):
    memo: Memo


class LoanReview(BaseModel):
    """What staff found out and chose for one loan. CCR carries nothing out."""

    # A policy in force that covers the hazard of the test.
    insurance: Literal["yes", "no", "unknown"] = "unknown"
    action: Literal[
        "revalue", "check_insurance", "talk_at_renewal", "provision",
        "accept_risk", "repay_or_collateral",
    ] | None = None
    note: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=500)
    ] | None = None

    @model_validator(mode="after")
    def check_reason(self):
        if self.action == "accept_risk" and not self.note:
            raise ValueError("Write why the risk is accepted.")
        return self


class CoveragePlanSummary(BaseModel):
    id: uuid.UUID
    goal: dict
    covered: str
    covered_pct: str
    loan_count: int
    created_at: datetime
    approved_at: datetime | None


class CoveragePlanRead(BaseModel):
    id: uuid.UUID
    mizan_test_id: uuid.UUID
    test_name: str
    is_demo: bool
    goal: dict
    result: dict
    reviews: dict[str, LoanReview]
    memo: str
    created_by: str
    created_at: datetime
    approved_by: str | None
    approved_at: datetime | None
    can_write_memo: bool


def _is_demo(test: MizanTest) -> bool:
    return test.is_synthetic or test.uses_demo_rates


def _calculate(test: MizanTest, goal: Goal) -> dict:
    if not is_unchanged(test):
        raise HTTPException(
            status_code=409,
            detail="The content of this test does not match its fingerprint.",
        )
    try:
        return _plain(make_plan(test, **goal.model_dump()))
    except CoveragePlanError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _plan(
    db: Session, test: MizanTest, plan_id: uuid.UUID, *, to_change: bool = False
) -> CoveragePlan:
    query = select(CoveragePlan).where(
        CoveragePlan.id == plan_id,
        CoveragePlan.mizan_test_id == test.id,
        CoveragePlan.organization_id == test.organization_id,
    )
    if to_change:
        query = query.with_for_update().execution_options(populate_existing=True)
    plan = db.scalar(query)
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found.")
    if to_change and plan.approved_at:
        raise HTTPException(
            status_code=409, detail="An approved plan cannot be changed."
        )
    return plan


def _read(
    db: Session, test: MizanTest, plan: CoveragePlan, provider: AIProvider | None
) -> CoveragePlanRead:
    def name(user_id):
        return db.scalar(select(User.full_name).where(User.id == user_id))

    return CoveragePlanRead(
        id=plan.id, mizan_test_id=test.id, test_name=test.name,
        is_demo=_is_demo(test), goal=plan.goal, result=plan.result,
        reviews=plan.reviews, memo=plan.memo,
        created_by=name(plan.created_by_user_id),
        created_at=plan.created_at, approved_at=plan.approved_at,
        approved_by=(
            name(plan.approved_by_user_id) if plan.approved_by_user_id else None
        ),
        can_write_memo=bool(
            provider and not plan.approved_at and plan.ai_calls < MAX_AI_CALLS
        ),
    )


def _audit(db, plan: CoveragePlan, user: User, action: str, **details) -> None:
    record_audit_event(
        db, organization_id=plan.organization_id, actor_user_id=user.id,
        action=f"coverage_plan.{action}", entity_type="coverage_plan",
        entity_id=plan.id,
        after_data={
            "mizan_test_id": str(plan.mizan_test_id),
            "memo_sha256": hashlib.sha256(plan.memo.encode()).hexdigest(),
            "reviews_sha256": hashlib.sha256(
                json.dumps(plan.reviews, sort_keys=True).encode()
            ).hexdigest(),
            **details,
        },
    )


@router.post("/coverage-goal", response_model=GoalRead)
async def read_coverage_goal(
    test_id: uuid.UUID,
    payload: GoalText,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
):
    """Turn a written goal into the form. The user checks it. Saves nothing."""

    test = get_test(db, org.id, test_id)
    require_demo_data(user, test.is_synthetic)
    if provider is None:
        raise HTTPException(status_code=503, detail="AI analysis is not configured.")
    enforce_ai_budget(db, org.id)
    # Recorded so the call counts against the bank's daily AI budget.
    record_audit_event(
        db, organization_id=org.id, actor_user_id=user.id,
        action="coverage_plan.goal_read", entity_type="mizan_test",
        entity_id=test.id,
    )
    db.commit()
    groups = test.summary["groups"]
    try:
        goal = await understand_goal(
            provider, text=payload.text,
            emirates=[name for name in groups["emirate"] if name != "unknown"],
            property_types=list(groups["property_type"]),
        )
        return {"goal": Goal(**goal) if goal else None}
    except ValueError:
        return {"goal": None}
    except Exception as exc:
        logger.exception("Reading a coverage goal failed.")
        raise HTTPException(
            status_code=502, detail="The AI service did not answer. Try again."
        ) from exc


@router.post("/coverage-plans/preview")
def preview_coverage_plan(
    test_id: uuid.UUID,
    goal: Goal,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
) -> dict:
    """Calculate a plan. Saves nothing."""

    return _calculate(get_test(db, org.id, test_id), goal)


@router.post("/coverage-plans", response_model=CoveragePlanRead, status_code=201)
def create_coverage_plan(
    test_id: uuid.UUID,
    goal: Goal,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
    language: Language = Query("en"),
):
    test = get_test(db, org.id, test_id)
    require_demo_data(user, test.is_synthetic)
    result = _calculate(test, goal)
    plan = CoveragePlan(
        id=uuid.uuid4(), organization_id=org.id, mizan_test_id=test.id,
        created_by_user_id=user.id, goal=_plain(goal.model_dump()), result=result,
        reviews={},
        memo=standard_memo(
            result, test_name=test.name, is_demo=_is_demo(test), language=language
        ),
    )
    db.add(plan)
    db.flush()
    _audit(
        db, plan, user, "created", goal=plan.goal, covered=result["covered"],
        loan_count=result["loan_count"],
    )
    db.commit()
    return _read(db, test, plan, provider)


@router.get("/coverage-plans", response_model=list[CoveragePlanSummary])
def list_coverage_plans(
    test_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
):
    test = get_test(db, org.id, test_id)
    plans = db.scalars(
        select(CoveragePlan).where(
            CoveragePlan.organization_id == org.id,
            CoveragePlan.mizan_test_id == test.id,
        ).order_by(CoveragePlan.created_at.desc(), CoveragePlan.id).limit(50)
    )
    return [
        {
            "id": plan.id, "goal": plan.goal, "created_at": plan.created_at,
            "approved_at": plan.approved_at,
            **{k: plan.result[k] for k in ("covered", "covered_pct", "loan_count")},
        }
        for plan in plans
    ]


@router.get("/coverage-plans/{plan_id}", response_model=CoveragePlanRead)
def read_coverage_plan(
    test_id: uuid.UUID,
    plan_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
):
    test = get_test(db, org.id, test_id)
    return _read(db, test, _plan(db, test, plan_id), provider)


@router.post("/coverage-plans/{plan_id}/ai-memo", response_model=CoveragePlanRead)
async def write_coverage_memo(
    test_id: uuid.UUID,
    plan_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
    language: Language = Query("en"),
):
    """Replace the draft memo with one written by Climate Guard AI."""

    test = get_test(db, org.id, test_id)
    require_demo_data(user, test.is_synthetic)
    if provider is None:
        raise HTTPException(status_code=503, detail="AI analysis is not configured.")
    enforce_ai_budget(db, org.id)
    plan = _plan(db, test, plan_id, to_change=True)
    if plan.ai_calls >= MAX_AI_CALLS:
        raise HTTPException(
            status_code=409, detail="The AI has written this memo five times already."
        )
    facts = memo_facts(
        plan.result, plan.goal, plan.reviews, hazard=test.hazard,
        is_demo=_is_demo(test),
    )
    # Counted before the call, so that nobody can repeat it freely.
    plan.ai_calls += 1
    db.commit()

    try:
        memo, model = await write_memo(provider, facts, language)
    except UnsupportedTextError as exc:
        logger.warning("Coverage memo refused: %s", exc)
        raise HTTPException(
            status_code=502,
            detail="The AI text did not match the plan, so it was not used.",
        ) from exc
    except Exception as exc:
        logger.exception("Writing a coverage memo failed.")
        raise HTTPException(
            status_code=502, detail="The AI service did not answer. Try again."
        ) from exc

    # Somebody may have approved the plan in the meantime.
    plan = _plan(db, test, plan_id, to_change=True)
    plan.memo = memo
    _audit(db, plan, user, "ai_memo_written", model=model, language=language)
    db.commit()
    return _read(db, test, plan, provider)


@router.put("/coverage-plans/{plan_id}/memo", response_model=CoveragePlanRead)
def update_coverage_memo(
    test_id: uuid.UUID,
    plan_id: uuid.UUID,
    payload: MemoUpdate,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
):
    test = get_test(db, org.id, test_id)
    require_demo_data(user, test.is_synthetic)
    plan = _plan(db, test, plan_id, to_change=True)
    plan.memo = payload.memo
    _audit(db, plan, user, "memo_updated")
    db.commit()
    return _read(db, test, plan, provider)


@router.put(
    "/coverage-plans/{plan_id}/reviews/{rank}", response_model=CoveragePlanRead
)
def review_loan(
    test_id: uuid.UUID,
    plan_id: uuid.UUID,
    rank: int,
    payload: LoanReview,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
):
    """Record the insurance and the chosen action of one loan of the plan."""

    test = get_test(db, org.id, test_id)
    require_demo_data(user, test.is_synthetic)
    plan = _plan(db, test, plan_id, to_change=True)
    if not 1 <= rank <= plan.result["loan_count"]:
        raise HTTPException(status_code=404, detail="Loan not found in this plan.")
    # A new dict: a change inside the old one would not be saved.
    plan.reviews = {**plan.reviews, str(rank): payload.model_dump()}
    _audit(
        db, plan, user, "loan_reviewed", rank=rank,
        insurance=payload.insurance, chosen_action=payload.action,
    )
    db.commit()
    return _read(db, test, plan, provider)


@router.post("/coverage-plans/{plan_id}/approve", response_model=CoveragePlanRead)
def approve_coverage_plan(
    test_id: uuid.UUID,
    plan_id: uuid.UUID,
    payload: MemoUpdate,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
):
    """Approve the plan with the memo that the user has on the screen."""

    test = get_test(db, org.id, test_id)
    require_demo_data(user, test.is_synthetic)
    plan = _plan(db, test, plan_id, to_change=True)
    plan.memo = payload.memo
    plan.approved_by_user_id = user.id
    plan.approved_at = datetime.now(timezone.utc)
    _audit(db, plan, user, "approved", covered=plan.result["covered"])
    db.commit()
    return _read(db, test, plan, provider)
