"""Resumable climate screening of a whole collateral portfolio.

A run stores one item per collateral when it starts, so no record can be
skipped silently: each one ends as succeeded, failed or skipped with a reason.
Work is done in short batches driven by the caller. Batches are claimed with
row locks, so parallel callers never process the same item, and items left
behind by an interrupted batch are picked up again.
"""

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ccr.models import (
    ClimateLocationScreening,
    ClimateScreeningRun,
    ClimateScreeningRunItem,
    Collateral,
)
from ccr.services.audit import record_audit_event
from ccr.services.climate_data_provider import (
    STATED_AREA_LEVEL,
    ClimateDataNotCoveredError,
    ClimateDataUnavailableError,
    ClimateDataValidationError,
    ClimateHazardResult,
)
from ccr.services.climate_location_screening import (
    CollateralLocationMissingError,
    CollateralScreeningNotFoundError,
)
from ccr.services.climate_screening_execution import (
    CollateralLocationChangedError,
    execute_climate_screening,
)
from ccr.services.collateral_climate_exposure import (
    get_collateral_climate_exposure_report,
)


logger = logging.getLogger(__name__)

ITEM_STATUSES = ("pending", "processing", "succeeded", "failed", "skipped")

# Keep each batch well below the client and gateway request timeouts.
BATCH_TIME_BUDGET_SECONDS = 20
CLAIM_TIMEOUT = timedelta(minutes=10)
MAX_PROVIDER_ATTEMPTS = 3
CONSECUTIVE_OUTAGES_BEFORE_PAUSE = 2

MISSING_COORDINATES = "MISSING_COORDINATES"
COLLATERAL_NOT_ACTIVE = "COLLATERAL_NOT_ACTIVE"
OUTSIDE_COVERAGE = "OUTSIDE_COVERAGE"
PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
INVALID_PROVIDER_DATA = "INVALID_PROVIDER_DATA"
LOCATION_CHANGED = "LOCATION_CHANGED"
INTERNAL_ERROR = "INTERNAL_ERROR"

# Not a failure: the result is saved, but the coordinates need a review.
STATED_EMIRATE = "STATED_EMIRATE"

RETRYABLE_REASONS = frozenset(
    {
        PROVIDER_UNAVAILABLE,
        INVALID_PROVIDER_DATA,
        LOCATION_CHANGED,
        INTERNAL_ERROR,
    }
)


class ScreeningRunError(Exception):
    """Base exception for screening runs."""


class ScreeningRunNotFoundError(ScreeningRunError):
    """The run does not exist in this organization."""


class ScreeningRunConflictError(ScreeningRunError):
    """The run's current state does not allow this operation."""


class NothingToScreenError(ScreeningRunError):
    """No collateral matches the requested scope."""


class _ClaimLostError(Exception):
    """Another worker took over this item after the claim expired."""


@dataclass(frozen=True)
class BatchOutcome:
    run: ClimateScreeningRun
    provider_unavailable: bool


def _now() -> datetime:
    return datetime.now(timezone.utc)


def count_items(db: Session, run_id: uuid.UUID) -> dict[str, int]:
    counts = dict.fromkeys(ITEM_STATUSES, 0)
    rows = db.execute(
        select(
            ClimateScreeningRunItem.status,
            func.count(ClimateScreeningRunItem.id),
        )
        .where(ClimateScreeningRunItem.run_id == run_id)
        .group_by(ClimateScreeningRunItem.status)
    )
    for status, count in rows:
        counts[status] = count
    return counts


def count_stated_emirate_items(db: Session, run_id: uuid.UUID) -> int:
    """Count results that rest on the written emirate, not on coordinates."""

    return db.scalar(
        select(func.count(ClimateScreeningRunItem.id)).where(
            ClimateScreeningRunItem.run_id == run_id,
            ClimateScreeningRunItem.reason_code == STATED_EMIRATE,
        )
    )


def get_run(
    db: Session,
    *,
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    lock: bool = False,
) -> ClimateScreeningRun:
    statement = select(ClimateScreeningRun).where(
        ClimateScreeningRun.id == run_id,
        ClimateScreeningRun.organization_id == organization_id,
    )
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )

    run = db.scalars(statement).one_or_none()

    if run is None:
        raise ScreeningRunNotFoundError("Screening run not found.")

    return run


def start_run(
    db: Session,
    *,
    organization_id: uuid.UUID,
    scope: str,
    max_age_days: int | None,
    actor_user_id: uuid.UUID | None,
) -> ClimateScreeningRun:
    """Create a run holding one item for every collateral in scope."""

    report = get_collateral_climate_exposure_report(
        db,
        organization_id=organization_id,
        max_age_days=max_age_days,
    )
    selected = [
        item
        for item in report.items
        if scope == "all"
        or item.needs_climate_screening
        or item.missing_hazards
    ]

    if not selected:
        raise NothingToScreenError("No collateral needs climate screening.")

    now = _now()
    has_work = any(item.location_available for item in selected)

    run = ClimateScreeningRun(
        organization_id=organization_id,
        requested_by_user_id=actor_user_id,
        scope=scope,
        status="active" if has_work else "completed",
        total_count=len(selected),
        completed_at=None if has_work else now,
    )

    try:
        db.add(run)
        db.flush()

        for item in selected:
            db.add(
                ClimateScreeningRunItem(
                    organization_id=organization_id,
                    run_id=run.id,
                    collateral_id=item.collateral_id,
                    status="pending" if item.location_available else "skipped",
                    reason_code=(
                        None if item.location_available else MISSING_COORDINATES
                    ),
                    finished_at=None if item.location_available else now,
                )
            )

        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="climate_screening_run.started",
            entity_type="climate_screening_run",
            entity_id=run.id,
            after_data={"scope": scope, "total_count": len(selected)},
        )
        db.commit()

    except IntegrityError as exc:
        db.rollback()
        raise ScreeningRunConflictError(
            "A climate screening run is already active for this organization."
        ) from exc
    except Exception:
        db.rollback()
        raise

    return run


def _claim_batch(
    db: Session,
    run: ClimateScreeningRun,
    limit: int,
) -> tuple[list[tuple[uuid.UUID, uuid.UUID, int]], datetime]:
    """Reserve items for this worker and release the row locks immediately."""

    claimed_at = _now()
    items = db.scalars(
        select(ClimateScreeningRunItem)
        .where(
            ClimateScreeningRunItem.run_id == run.id,
            or_(
                ClimateScreeningRunItem.status == "pending",
                and_(
                    ClimateScreeningRunItem.status == "processing",
                    ClimateScreeningRunItem.claimed_at
                    < claimed_at - CLAIM_TIMEOUT,
                ),
            ),
        )
        # Items that already hit an outage go last, so that one problem
        # location cannot hold back the rest of the portfolio.
        .order_by(
            ClimateScreeningRunItem.attempts,
            ClimateScreeningRunItem.created_at,
            ClimateScreeningRunItem.id,
        )
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()

    for item in items:
        item.status = "processing"
        item.claimed_at = claimed_at

    claims = [(item.id, item.collateral_id, item.attempts) for item in items]
    db.commit()
    return claims, claimed_at


def _settle(
    db: Session,
    item_id: uuid.UUID,
    claim: datetime,
    **values,
) -> None:
    """Write an item's outcome only while this worker still owns it."""

    result = db.execute(
        update(ClimateScreeningRunItem)
        .where(
            ClimateScreeningRunItem.id == item_id,
            ClimateScreeningRunItem.status == "processing",
            ClimateScreeningRunItem.claimed_at == claim,
        )
        .values(updated_at=_now(), **values)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise _ClaimLostError


def _finish_run_if_done(
    db: Session,
    *,
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
) -> ClimateScreeningRun:
    run = get_run(
        db, organization_id=organization_id, run_id=run_id, lock=True
    )
    counts = count_items(db, run.id)

    if (
        run.status == "active"
        and not counts["pending"]
        and not counts["processing"]
    ):
        run.status = "completed"
        run.completed_at = _now()
        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="climate_screening_run.completed",
            entity_type="climate_screening_run",
            entity_id=run.id,
            after_data={"total_count": run.total_count, **counts},
        )

    db.commit()
    return run


def process_batch(
    db: Session,
    *,
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    provider,
    actor_user_id: uuid.UUID | None,
    limit: int,
) -> BatchOutcome:
    """Screen the next items of an active run within a bounded time."""

    run = get_run(db, organization_id=organization_id, run_id=run_id)

    if run.status != "active":
        raise ScreeningRunConflictError("This screening run is not active.")

    claims, claimed_at = _claim_batch(db, run, limit)
    deadline = time.monotonic() + BATCH_TIME_BUDGET_SECONDS
    consecutive_outages = 0
    provider_unavailable = False

    for index, (item_id, collateral_id, attempts) in enumerate(claims):
        out_of_time = index > 0 and time.monotonic() >= deadline

        if out_of_time or provider_unavailable:
            outcome = {"status": "pending", "claimed_at": None}
        else:
            outcome = _screen_item(
                db,
                organization_id=organization_id,
                run_id=run_id,
                item_id=item_id,
                collateral_id=collateral_id,
                attempts=attempts,
                claimed_at=claimed_at,
                provider=provider,
                actor_user_id=actor_user_id,
            )

            if outcome and outcome.get("reason_code") == PROVIDER_UNAVAILABLE:
                consecutive_outages += 1
                provider_unavailable = (
                    consecutive_outages >= CONSECUTIVE_OUTAGES_BEFORE_PAUSE
                )
            else:
                consecutive_outages = 0

        if outcome:
            try:
                _settle(db, item_id, claimed_at, **outcome)
                db.commit()
            except _ClaimLostError:
                db.rollback()

    run = _finish_run_if_done(
        db,
        organization_id=organization_id,
        run_id=run_id,
        actor_user_id=actor_user_id,
    )

    # A lone remaining item that hit an outage also means: wait, then resume.
    still_waiting = consecutive_outages > 0 and run.status == "active"
    return BatchOutcome(run, provider_unavailable or still_waiting)


def _screen_item(
    db: Session,
    *,
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    item_id: uuid.UUID,
    collateral_id: uuid.UUID,
    attempts: int,
    claimed_at: datetime,
    provider,
    actor_user_id: uuid.UUID | None,
) -> dict | None:
    """Screen one item. Returns the outcome to store, or None if saved."""

    def mark_succeeded(
        screening: ClimateLocationScreening,
        results: list[ClimateHazardResult],
    ) -> None:
        by_stated_emirate = any(
            result.administrative_level == STATED_AREA_LEVEL
            for result in results
        )
        _settle(
            db,
            item_id,
            claimed_at,
            status="succeeded",
            reason_code=STATED_EMIRATE if by_stated_emirate else None,
            attempts=attempts + 1,
            finished_at=_now(),
            screening_id=screening.id,
        )

    status = "failed"

    try:
        execute_climate_screening(
            db,
            organization_id=organization_id,
            collateral_id=collateral_id,
            provider=provider,
            actor_user_id=actor_user_id,
            run_id=run_id,
            before_commit=mark_succeeded,
        )
        return None

    except _ClaimLostError:
        return None
    except CollateralScreeningNotFoundError:
        status, reason = "skipped", COLLATERAL_NOT_ACTIVE
    except CollateralLocationMissingError:
        status, reason = "skipped", MISSING_COORDINATES
    except CollateralLocationChangedError:
        reason = LOCATION_CHANGED
    except ClimateDataNotCoveredError:
        reason = OUTSIDE_COVERAGE
    except ClimateDataUnavailableError:
        reason = PROVIDER_UNAVAILABLE
        if attempts + 1 < MAX_PROVIDER_ATTEMPTS:
            status = "pending"
    except ClimateDataValidationError:
        reason = INVALID_PROVIDER_DATA
    except Exception:
        # One broken record must never stop the rest of the portfolio.
        logger.exception("Climate screening failed for run item %s.", item_id)
        reason = INTERNAL_ERROR

    db.rollback()

    return {
        "status": status,
        "reason_code": reason,
        "attempts": attempts + 1,
        "claimed_at": None,
        "finished_at": None if status == "pending" else _now(),
    }


def cancel_run(
    db: Session,
    *,
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
) -> ClimateScreeningRun:
    """Stop a run. Results that were already saved are kept."""

    run = get_run(
        db, organization_id=organization_id, run_id=run_id, lock=True
    )

    if run.status != "active":
        db.rollback()
        raise ScreeningRunConflictError("This screening run is not active.")

    run.status = "cancelled"
    run.completed_at = _now()
    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="climate_screening_run.cancelled",
        entity_type="climate_screening_run",
        entity_id=run.id,
        after_data=count_items(db, run.id),
    )
    db.commit()
    return run


def retry_run(
    db: Session,
    *,
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
) -> ClimateScreeningRun:
    """Queue a completed run's temporary failures again."""

    run = get_run(
        db, organization_id=organization_id, run_id=run_id, lock=True
    )

    if run.status != "completed":
        db.rollback()
        raise ScreeningRunConflictError(
            "Only a completed screening run can be retried."
        )

    try:
        requeued = db.execute(
            update(ClimateScreeningRunItem)
            .where(
                ClimateScreeningRunItem.run_id == run.id,
                ClimateScreeningRunItem.status == "failed",
                ClimateScreeningRunItem.reason_code.in_(RETRYABLE_REASONS),
            )
            .values(
                status="pending",
                reason_code=None,
                attempts=0,
                finished_at=None,
                updated_at=_now(),
            )
            .execution_options(synchronize_session=False)
        ).rowcount

        if not requeued:
            raise ScreeningRunConflictError(
                "This run has no failures that can be retried."
            )

        run.status = "active"
        run.completed_at = None
        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="climate_screening_run.retried",
            entity_type="climate_screening_run",
            entity_id=run.id,
            after_data={"requeued_count": requeued},
        )
        db.commit()

    except IntegrityError as exc:
        db.rollback()
        raise ScreeningRunConflictError(
            "A climate screening run is already active for this organization."
        ) from exc
    except Exception:
        db.rollback()
        raise

    return run


def list_run_items(
    db: Session,
    *,
    run_id: uuid.UUID,
    status: str | None,
    limit: int,
    offset: int,
) -> tuple[list[tuple[ClimateScreeningRunItem, str]], int]:
    """Return run items with their collateral reference."""

    conditions = [ClimateScreeningRunItem.run_id == run_id]
    if status is not None:
        conditions.append(ClimateScreeningRunItem.status == status)

    total = (
        db.scalar(
            select(func.count(ClimateScreeningRunItem.id)).where(*conditions)
        )
        or 0
    )
    rows = db.execute(
        select(ClimateScreeningRunItem, Collateral.external_ref)
        .join(
            Collateral,
            Collateral.id == ClimateScreeningRunItem.collateral_id,
        )
        .where(*conditions)
        .order_by(Collateral.external_ref, ClimateScreeningRunItem.id)
        .limit(limit)
        .offset(offset)
    ).all()

    return [(item, reference) for item, reference in rows], total
