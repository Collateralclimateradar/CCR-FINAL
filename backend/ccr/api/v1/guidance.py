"""What a record needs next, and an explanation on request."""

import logging
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.ai.dependencies import get_optional_ai_provider
from ccr.ai.providers.base import AIProvider
from ccr.ai.services.facts import UnsupportedTextError
from ccr.ai.services.guidance import explain, hide_names, put_names_back
from ccr.services.ai_budget import reserve_ai_call
from ccr.api.auth_deps import EDITOR_ROLES, require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.api.v1.audit import READ_ROLES as AUDIT_ROLES
from ccr.db.session import get_db
from ccr.models import Loan, Organization, User, UserRole
from ccr.services.audit import record_audit_event
from ccr.services.guidance import (
    audit_week,
    collateral_facts,
    collateral_steps,
    exposure_of,
    loan_guidance,
)
from ccr.services.mizan_tests import uae_today

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/organizations/{organization_id}/guidance", tags=["guidance"]
)

Language = Literal["ar", "en"]


class Guidance(BaseModel):
    steps: list[str]
    # Whether an explanation can be asked for.
    can_explain: bool


class Explanation(BaseModel):
    text: str


class PersonWeek(BaseModel):
    name: str | None
    count: int
    actions: dict[str, int]


class AuditWeek(BaseModel):
    count: int
    people: list[PersonWeek]
    can_explain: bool


class ProblemGroup(BaseModel):
    """A kind of problem. The patterns keep file contents out."""

    code: Annotated[str, StringConstraints(pattern=r"^[A-Z_]{1,50}$")]
    field: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")] | None = None
    severity: Literal["error", "warning"]
    count: int = Field(ge=1)


class FileProblems(BaseModel):
    total_rows: int = Field(ge=0)
    valid_rows: int = Field(ge=0)
    problems: list[ProblemGroup] = Field(min_length=1, max_length=60)


async def _explain(
    db: Session, org: Organization, user: User, provider: AIProvider | None,
    topic: str, facts: dict, language: str, *,
    entity: tuple[str, uuid.UUID], names: tuple[str, ...] = (),
) -> str:
    if provider is None:
        raise HTTPException(status_code=503, detail="AI analysis is not configured.")
    reserve_ai_call(db, org.id, user.id, "guidance")
    try:
        text, model = await explain(provider, topic, facts, language, names)
    except UnsupportedTextError as exc:
        logger.warning("Explanation refused: %s", exc)
        raise HTTPException(
            status_code=502,
            detail="The AI text did not match the records, so it was not used.",
        ) from exc
    except Exception as exc:
        logger.exception("Explanation failed.")
        raise HTTPException(
            status_code=502, detail="The AI service did not answer. Try again."
        ) from exc
    record_audit_event(
        db, organization_id=org.id, actor_user_id=user.id,
        action="guidance.ai_written", entity_type=entity[0], entity_id=entity[1],
        after_data={"topic": topic, "language": language, "model": model},
    )
    db.commit()
    return text


def _exposure(db, org, collateral_id):
    item = exposure_of(db, org, collateral_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Collateral not found.")
    return item


def _loan(db, org, loan_id) -> Loan:
    loan = db.scalar(
        select(Loan).where(Loan.id == loan_id, Loan.organization_id == org.id)
    )
    if loan is None:
        raise HTTPException(status_code=404, detail="Loan not found.")
    return loan


@router.get("/collaterals/{collateral_id}", response_model=Guidance)
def read_collateral_guidance(
    collateral_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
):
    item = _exposure(db, org, collateral_id)
    return Guidance(
        steps=collateral_steps(item, uae_today()), can_explain=bool(provider)
    )


@router.post("/collaterals/{collateral_id}", response_model=Explanation)
async def explain_collateral(
    collateral_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
    language: Language = Query("en"),
):
    item = _exposure(db, org, collateral_id)
    facts = collateral_facts(item, collateral_steps(item, uae_today()))
    return {"text": await _explain(
        db, org, user, provider, "collateral", facts, language,
        entity=("collateral", collateral_id), names=(item.external_reference,),
    )}


@router.get("/loans/{loan_id}", response_model=Guidance)
def read_loan_guidance(
    loan_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
):
    steps, _ = loan_guidance(db, org, _loan(db, org, loan_id), uae_today())
    return Guidance(steps=steps, can_explain=bool(provider))


@router.post("/loans/{loan_id}", response_model=Explanation)
async def explain_loan(
    loan_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
    language: Language = Query("en"),
):
    loan = _loan(db, org, loan_id)
    _, facts = await run_in_threadpool(loan_guidance, db, org, loan, uae_today())
    return {"text": await _explain(
        db, org, user, provider, "loan", facts, language,
        entity=("loan", loan_id),
        names=tuple(p["reference"] for p in facts["properties"]),
    )}


@router.post("/import", response_model=Explanation)
async def explain_import_problems(
    payload: FileProblems,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
    language: Language = Query("en"),
):
    facts = {
        **payload.model_dump(),
        # The limits a correct file must keep, so that they can be named.
        "latitude_range_uae": ["22", "26.5"], "longitude_range_uae": ["51", "56.5"],
    }
    return {"text": await _explain(
        db, org, user, provider, "import", facts, language,
        entity=("organization", org.id),
    )}


@router.get("/audit-week", response_model=AuditWeek)
def read_audit_week(
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*AUDIT_ROLES)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
):
    week = audit_week(db, org.id)
    return {**week, "can_explain": bool(provider and week["count"])}


@router.post("/audit-week", response_model=Explanation)
async def explain_audit_week(
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(UserRole.ADMIN, UserRole.ANALYST)),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
    language: Language = Query("en"),
):
    facts, people = hide_names(await run_in_threadpool(audit_week, db, org.id))
    text = await _explain(
        db, org, user, provider, "audit", facts, language,
        entity=("organization", org.id),
    )
    return {"text": put_names_back(text, people, language)}
