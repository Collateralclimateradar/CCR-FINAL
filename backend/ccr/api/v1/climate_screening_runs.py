"""Portfolio climate screening endpoints."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.api.auth_deps import require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.api.v1.climate_location_screening import get_climate_data_provider
from ccr.db.session import get_db
from ccr.models import ClimateScreeningRun, Organization, User, UserRole
from ccr.services.climate_screening_policy import (
    get_climate_screening_max_age_days,
)
from ccr.services.climate_screening_runs import (
    NothingToScreenError,
    ScreeningRunConflictError,
    ScreeningRunError,
    ScreeningRunNotFoundError,
    cancel_run,
    count_items,
    count_stated_emirate_items,
    get_run,
    list_run_items,
    process_batch,
    retry_run,
    start_run,
)
from ccr.services.thinkhazard_provider import ThinkHazardProvider
from ccr.services.report_queue import report_turn


router = APIRouter(
    prefix="/organizations/{organization_id}/climate-screening-runs",
    tags=["climate-screening-runs"],
)

require_screener = require_roles(
    UserRole.ADMIN,
    UserRole.ANALYST,
    UserRole.PLATFORM_ADMIN,
)

ItemStatus = Literal["pending", "processing", "succeeded", "failed", "skipped"]


class ScreeningRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["needing", "all"] = "needing"


class ScreeningRunRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    requested_by_user_id: uuid.UUID | None
    scope: str
    status: str
    total_count: int
    counts: dict[str, int]
    # Succeeded, but by the written emirate: the coordinates need a review.
    stated_emirate_count: int
    created_at: datetime
    completed_at: datetime | None


class ScreeningRunBatchRead(ScreeningRunRead):
    # True when the caller should wait before asking for the next batch.
    provider_unavailable: bool


class ScreeningRunItemRead(BaseModel):
    collateral_id: uuid.UUID
    external_ref: str
    status: str
    reason_code: str | None
    attempts: int
    finished_at: datetime | None
    screening_id: uuid.UUID | None


def _serialize(db: Session, run: ClimateScreeningRun) -> dict:
    return {
        **{
            field: getattr(run, field)
            for field in ScreeningRunRead.model_fields
            if field not in ("counts", "stated_emirate_count")
        },
        "counts": count_items(db, run.id),
        "stated_emirate_count": count_stated_emirate_items(db, run.id),
    }


def _http_error(exc: ScreeningRunError) -> HTTPException:
    status_code = {
        ScreeningRunNotFoundError: 404,
        ScreeningRunConflictError: 409,
        NothingToScreenError: 422,
    }[type(exc)]
    return HTTPException(status_code=status_code, detail=str(exc))


@router.post("", response_model=ScreeningRunRead, status_code=201)
def start_screening_run(
    payload: ScreeningRunCreate,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_screener),
):
    """Queue every collateral in scope for climate screening."""

    try:
        with report_turn(db):
            run = start_run(
                db,
                organization_id=org.id,
                scope=payload.scope,
                max_age_days=get_climate_screening_max_age_days(org),
                actor_user_id=user.id,
            )
    except ScreeningRunError as exc:
        raise _http_error(exc) from exc

    return _serialize(db, run)


@router.get("", response_model=list[ScreeningRunRead])
def list_screening_runs(
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    limit: int = Query(10, ge=1, le=50),
    offset: int = Query(0, ge=0),
):
    runs = db.scalars(
        select(ClimateScreeningRun)
        .where(ClimateScreeningRun.organization_id == org.id)
        .order_by(
            ClimateScreeningRun.created_at.desc(),
            ClimateScreeningRun.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    ).all()
    return [_serialize(db, run) for run in runs]


@router.get("/{run_id}", response_model=ScreeningRunRead)
def read_screening_run(
    run_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
):
    try:
        run = get_run(db, organization_id=org.id, run_id=run_id)
    except ScreeningRunError as exc:
        raise _http_error(exc) from exc

    return _serialize(db, run)


@router.get("/{run_id}/items", response_model=list[ScreeningRunItemRead])
def read_screening_run_items(
    run_id: uuid.UUID,
    response: Response,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    status: ItemStatus | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """List what happened to each collateral in the run."""

    try:
        run = get_run(db, organization_id=org.id, run_id=run_id)
    except ScreeningRunError as exc:
        raise _http_error(exc) from exc

    rows, total = list_run_items(
        db, run_id=run.id, status=status, limit=limit, offset=offset
    )
    response.headers["X-Total-Count"] = str(total)

    return [
        {
            "collateral_id": item.collateral_id,
            "external_ref": reference,
            "status": item.status,
            "reason_code": item.reason_code,
            "attempts": item.attempts,
            "finished_at": item.finished_at,
            "screening_id": item.screening_id,
        }
        for item, reference in rows
    ]


@router.post("/{run_id}/process", response_model=ScreeningRunBatchRead)
def process_screening_run(
    run_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_screener),
    provider: ThinkHazardProvider = Depends(get_climate_data_provider),
    limit: int = Query(25, ge=1, le=100),
):
    """Screen the next batch. Call again until the run is completed."""

    try:
        outcome = process_batch(
            db,
            organization_id=org.id,
            run_id=run_id,
            provider=provider,
            actor_user_id=user.id,
            limit=limit,
        )
    except ScreeningRunError as exc:
        raise _http_error(exc) from exc

    return {
        **_serialize(db, outcome.run),
        "provider_unavailable": outcome.provider_unavailable,
    }


@router.post("/{run_id}/cancel", response_model=ScreeningRunRead)
def cancel_screening_run(
    run_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_screener),
):
    try:
        run = cancel_run(
            db,
            organization_id=org.id,
            run_id=run_id,
            actor_user_id=user.id,
        )
    except ScreeningRunError as exc:
        raise _http_error(exc) from exc

    return _serialize(db, run)


@router.post("/{run_id}/retry", response_model=ScreeningRunRead)
def retry_screening_run(
    run_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_screener),
):
    try:
        run = retry_run(
            db,
            organization_id=org.id,
            run_id=run_id,
            actor_user_id=user.id,
        )
    except ScreeningRunError as exc:
        raise _http_error(exc) from exc

    return _serialize(db, run)
