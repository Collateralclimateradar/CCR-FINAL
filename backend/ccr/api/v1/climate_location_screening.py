
"""Authenticated geographic climate screening for bank collateral."""

import uuid
from datetime import datetime, timezone
from math import isclose
from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ccr.api.auth_deps import get_current_user, require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import (
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Collateral,
    Organization,
    User,
    UserRole,
)
from ccr.services.audit import record_audit_event
from ccr.services.climate_data_provider import (
    ClimateDataUnavailableError,
    ClimateDataValidationError,
    ClimateHazard,
    HazardLevel,
)
from ccr.services.climate_location_screening import (
    DEFAULT_HAZARDS,
    CollateralLocationMissingError,
    CollateralScreeningNotFoundError,
    screen_collateral_location,
)
from ccr.services.climate_screening_lifecycle import (
    assess_climate_screening_lifecycle,
)
from ccr.services.climate_screening_policy import (
    get_climate_screening_max_age_days,
)
from ccr.services.thinkhazard_client import ThinkHazardClient
from ccr.services.thinkhazard_provider import ThinkHazardProvider
from ccr.services.uae_emirate_resolver import UAEEmirateResolver


ASSESSMENT_NOTICE = (
    "This result is an administrative-area climate hazard screening. "
    "It is not a property-level risk determination, a site-specific "
    "engineering assessment, or an estimate of financial loss. "
    "Hazard classifications do not by themselves measure collateral "
    "exposure, vulnerability, or expected financial impact."
)


router = APIRouter(
    prefix="/organizations/{organization_id}/collaterals",
    tags=["climate-location-screening"],
)


def get_climate_data_provider() -> ThinkHazardProvider:
    """Build the UAE geographic screening provider."""

    return ThinkHazardProvider(
        client=ThinkHazardClient(),
        division_resolver=UAEEmirateResolver(),
    )


class ClimateLocationScreeningRequest(BaseModel):
    """Hazards requested for a collateral location screening."""

    model_config = ConfigDict(extra="forbid")

    hazards: list[ClimateHazard] = Field(
        default_factory=lambda: list(DEFAULT_HAZARDS),
        min_length=1,
        max_length=len(DEFAULT_HAZARDS),
    )

    @field_validator("hazards")
    @classmethod
    def reject_duplicate_hazards(
        cls,
        hazards: list[ClimateHazard],
    ) -> list[ClimateHazard]:
        if len(hazards) != len(set(hazards)):
            raise ValueError("Duplicate hazards are not allowed.")
        return hazards


class ClimateHazardResultRead(BaseModel):
    """A normalized geographic hazard classification."""

    hazard: ClimateHazard
    level: HazardLevel
    source: str
    retrieved_at: datetime
    latitude: float
    longitude: float
    raw_category: str | None
    reference_url: str | None
    assessment_scope: str
    administrative_area: str | None
    administrative_level: str | None


class ClimateLocationScreeningRead(BaseModel):
    """Response returned by the geographic screening endpoint."""

    screening_id: uuid.UUID
    collateral_id: uuid.UUID
    provider: str
    screened_at: datetime
    assessment_notice: str
    results: list[ClimateHazardResultRead]


class ClimateLocationScreeningHistoryItem(BaseModel):
    """One previously persisted screening and its hazard results."""

    screening_id: uuid.UUID
    collateral_id: uuid.UUID
    latitude: float
    longitude: float
    screened_at: datetime
    retrieved_at: datetime
    is_synthetic: bool
    results: list[ClimateHazardResultRead]


class ClimateLocationScreeningHistoryRead(BaseModel):
    """Paginated screening history for one collateral."""

    collateral_id: uuid.UUID
    page: int
    page_size: int
    total: int
    pages: int
    assessment_notice: str
    items: list[ClimateLocationScreeningHistoryItem]


class ClimateLocationScreeningStatusRead(BaseModel):
    """Current screening lifecycle status and latest saved results."""

    collateral_id: uuid.UUID
    has_screening: bool
    location_available: bool
    location_changed_since_last_screening: bool
    needs_screening: bool
    last_screened_at: datetime | None
    last_screened_latitude: float | None
    last_screened_longitude: float | None

    # Screening freshness is distinct from provider data freshness.
    freshness_status: Literal["fresh", "stale", "unknown"]
    screening_age_days: int | None

    assessment_notice: str
    latest_results: list[ClimateHazardResultRead]


def _read_hazard_result(
    result: ClimateLocationHazardResult,
) -> ClimateHazardResultRead:
    """Convert a persisted hazard result into the API response model."""

    return ClimateHazardResultRead(
        hazard=result.hazard,
        level=result.level,
        source=result.source,
        retrieved_at=result.retrieved_at,
        latitude=float(result.latitude),
        longitude=float(result.longitude),
        raw_category=result.raw_category,
        reference_url=result.reference_url,
        assessment_scope=result.assessment_scope,
        administrative_area=result.administrative_area,
        administrative_level=result.administrative_level,
    )


@router.get(
    "/{collateral_id}/climate-location-screening-status",
    response_model=ClimateLocationScreeningStatusRead,
)
def get_climate_location_screening_status(
    collateral_id: uuid.UUID,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return current screening status without calling the provider."""

    collateral_statement = select(Collateral).where(
        Collateral.id == collateral_id,
        Collateral.organization_id == org.id,
        Collateral.is_archived.is_(False),
    )

    collateral = db.execute(
        collateral_statement
    ).scalar_one_or_none()

    if collateral is None:
        raise HTTPException(
            status_code=404,
            detail="Collateral not found.",
        )

    latest_screening_statement = (
        select(ClimateLocationScreening)
        .where(
            ClimateLocationScreening.organization_id == org.id,
            ClimateLocationScreening.collateral_id == collateral.id,
        )
        .order_by(
            ClimateLocationScreening.screened_at.desc(),
            ClimateLocationScreening.id.desc(),
        )
        .limit(1)
    )

    latest_screening = db.execute(
        latest_screening_statement
    ).scalar_one_or_none()

    # DateTime(timezone=True) is the database contract for screened_at.
    # SQLite drops tzinfo when reading this column, so restore UTC at
    # this persistence boundary. The lifecycle service itself continues
    # to reject arbitrary naive timestamps from other callers.
    lifecycle_screening = latest_screening

    if latest_screening is not None:
        screened_at = latest_screening.screened_at

        if (
            screened_at.tzinfo is None
            or screened_at.utcoffset() is None
        ):
            screened_at = screened_at.replace(tzinfo=timezone.utc)

        lifecycle_screening = SimpleNamespace(
            latitude=latest_screening.latitude,
            longitude=latest_screening.longitude,
            screened_at=screened_at,
        )

    # Use only this organization's configured policy.
    # None means no age-based expiry is assumed.
    max_age_days = get_climate_screening_max_age_days(org)

    lifecycle = assess_climate_screening_lifecycle(
        collateral=collateral,
        latest_screening=lifecycle_screening,
        max_age_days=max_age_days,
    )

    latest_results: list[ClimateHazardResultRead] = []

    if latest_screening is not None:
        results_statement = (
            select(ClimateLocationHazardResult)
            .where(
                ClimateLocationHazardResult.organization_id == org.id,
                ClimateLocationHazardResult.collateral_id
                == collateral.id,
                ClimateLocationHazardResult.screening_id
                == latest_screening.id,
            )
            .order_by(ClimateLocationHazardResult.hazard.asc())
        )

        stored_results = db.scalars(results_statement).all()

        latest_results = [
            _read_hazard_result(result)
            for result in stored_results
        ]

    return ClimateLocationScreeningStatusRead(
        collateral_id=collateral.id,
        has_screening=lifecycle.has_screening,
        location_available=lifecycle.location_available,
        location_changed_since_last_screening=(
            lifecycle.location_changed_since_last_screening
        ),
        needs_screening=lifecycle.needs_screening,
        last_screened_at=lifecycle.last_screened_at,
        last_screened_latitude=lifecycle.last_screened_latitude,
        last_screened_longitude=lifecycle.last_screened_longitude,
        freshness_status=lifecycle.freshness_status,
        screening_age_days=lifecycle.screening_age_days,
        assessment_notice=ASSESSMENT_NOTICE,
        latest_results=latest_results,
    )


@router.get(
    "/{collateral_id}/climate-location-screenings",
    response_model=ClimateLocationScreeningHistoryRead,
)
def get_climate_location_screening_history(
    collateral_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return persisted screening history without calling the provider."""

    collateral_statement = select(Collateral).where(
        Collateral.id == collateral_id,
        Collateral.organization_id == org.id,
        Collateral.is_archived.is_(False),
    )

    collateral = db.execute(
        collateral_statement
    ).scalar_one_or_none()

    if collateral is None:
        raise HTTPException(
            status_code=404,
            detail="Collateral not found.",
        )

    history_filter = (
        ClimateLocationScreening.organization_id == org.id,
        ClimateLocationScreening.collateral_id == collateral.id,
    )

    total = db.scalar(
        select(func.count(ClimateLocationScreening.id)).where(
            *history_filter
        )
    ) or 0

    pages = (total + page_size - 1) // page_size
    offset = (page - 1) * page_size

    screening_statement = (
        select(ClimateLocationScreening)
        .where(*history_filter)
        .order_by(
            ClimateLocationScreening.screened_at.desc(),
            ClimateLocationScreening.id.desc(),
        )
        .offset(offset)
        .limit(page_size)
    )

    screenings = db.scalars(screening_statement).all()

    screening_ids = [screening.id for screening in screenings]

    results_by_screening: dict[
        uuid.UUID, list[ClimateHazardResultRead]
    ] = {
        screening_id: []
        for screening_id in screening_ids
    }

    if screening_ids:
        results_statement = (
            select(ClimateLocationHazardResult)
            .where(
                ClimateLocationHazardResult.organization_id == org.id,
                ClimateLocationHazardResult.collateral_id
                == collateral.id,
                ClimateLocationHazardResult.screening_id.in_(
                    screening_ids
                ),
            )
            .order_by(
                ClimateLocationHazardResult.hazard.asc()
            )
        )

        stored_results = db.scalars(results_statement).all()

        for result in stored_results:
            results_by_screening[result.screening_id].append(
                _read_hazard_result(result)
            )

    items = [
        ClimateLocationScreeningHistoryItem(
            screening_id=screening.id,
            collateral_id=screening.collateral_id,
            latitude=float(screening.latitude),
            longitude=float(screening.longitude),
            screened_at=screening.screened_at,
            retrieved_at=screening.retrieved_at,
            is_synthetic=screening.is_synthetic,
            results=results_by_screening[screening.id],
        )
        for screening in screenings
    ]

    return ClimateLocationScreeningHistoryRead(
        collateral_id=collateral.id,
        page=page,
        page_size=page_size,
        total=total,
        pages=pages,
        assessment_notice=ASSESSMENT_NOTICE,
        items=items,
    )


@router.post(
    "/{collateral_id}/climate-location-screening",
    response_model=ClimateLocationScreeningRead,
)
def screen_collateral_climate_location(
    collateral_id: uuid.UUID,
    payload: ClimateLocationScreeningRequest,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            UserRole.ADMIN,
            UserRole.ANALYST,
            UserRole.PLATFORM_ADMIN,
        )
    ),
    provider: ThinkHazardProvider = Depends(
        get_climate_data_provider
    ),
):
    """Screen collateral, persist results, and audit atomically."""

    try:
        results = screen_collateral_location(
            db,
            organization_id=org.id,
            collateral_id=collateral_id,
            provider=provider,
            hazards=tuple(payload.hazards),
        )

    except CollateralScreeningNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="Collateral not found.",
        ) from exc

    except CollateralLocationMissingError as exc:
        raise HTTPException(
            status_code=422,
            detail=(
                "Collateral must have valid coordinates "
                "before screening."
            ),
        ) from exc

    except ClimateDataUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail="Climate data is temporarily unavailable.",
        ) from exc

    except ClimateDataValidationError as exc:
        raise HTTPException(
            status_code=502,
            detail="The climate data provider returned invalid data.",
        ) from exc

    screened_at = datetime.now(timezone.utc)

    # Refresh and lock the collateral row after the provider call.
    # PostgreSQL holds this lock until the transaction ends.
    collateral_statement = (
        select(Collateral)
        .where(
            Collateral.id == collateral_id,
            Collateral.organization_id == org.id,
            Collateral.is_archived.is_(False),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    collateral = db.execute(
        collateral_statement
    ).scalar_one_or_none()

    if collateral is None:
        db.rollback()
        raise HTTPException(
            status_code=404,
            detail="Collateral not found.",
        )

    # Reject results if the collateral location changed during
    # the external provider request.
    if (
        collateral.latitude is None
        or collateral.longitude is None
        or not results
        or any(
            not (
                isclose(
                    float(collateral.latitude),
                    result.latitude,
                    rel_tol=0.0,
                    abs_tol=0.000001,
                )
                and isclose(
                    float(collateral.longitude),
                    result.longitude,
                    rel_tol=0.0,
                    abs_tol=0.000001,
                )
            )
            for result in results
        )
    ):
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=(
                "Collateral location changed during screening. "
                "Please retry the screening."
            ),
        )

    retrieved_at = max(
        (result.retrieved_at for result in results),
        default=screened_at,
    )

    screening = ClimateLocationScreening(
        organization_id=org.id,
        collateral_id=collateral.id,
        latitude=collateral.latitude,
        longitude=collateral.longitude,
        screened_at=screened_at,
        retrieved_at=retrieved_at,
        is_synthetic=collateral.is_synthetic,
    )

    try:
        db.add(screening)
        db.flush()

        for result in results:
            hazard_result = ClimateLocationHazardResult(
                organization_id=org.id,
                collateral_id=collateral.id,
                screening_id=screening.id,
                hazard=result.hazard.value,
                level=result.level.value,
                source=result.source,
                retrieved_at=result.retrieved_at,
                latitude=result.latitude,
                longitude=result.longitude,
                raw_category=result.raw_category,
                reference_url=result.reference_url,
                assessment_scope=result.assessment_scope,
                administrative_area=result.administrative_area,
                administrative_level=result.administrative_level,
            )
            db.add(hazard_result)

        record_audit_event(
            db,
            organization_id=org.id,
            actor_user_id=user.id,
            action="collateral.climate_location_screened",
            entity_type="collateral",
            entity_id=collateral.id,
            after_data={
                "provider": provider.name,
                "screening_id": str(screening.id),
                "hazards_requested": [
                    hazard.value for hazard in payload.hazards
                ],
                "result_count": len(results),
                "assessment_scopes": sorted(
                    {
                        result.assessment_scope
                        for result in results
                    }
                ),
                "screened_at": screened_at.isoformat(),
                "is_synthetic": collateral.is_synthetic,
            },
        )

        db.commit()

    except Exception:
        db.rollback()
        raise

    return ClimateLocationScreeningRead(
        screening_id=screening.id,
        collateral_id=collateral.id,
        provider=provider.name,
        screened_at=screened_at,
        assessment_notice=ASSESSMENT_NOTICE,
        results=[
            ClimateHazardResultRead(
                hazard=result.hazard,
                level=result.level,
                source=result.source,
                retrieved_at=result.retrieved_at,
                latitude=result.latitude,
                longitude=result.longitude,
                raw_category=result.raw_category,
                reference_url=result.reference_url,
                assessment_scope=result.assessment_scope,
                administrative_area=result.administrative_area,
                administrative_level=result.administrative_level,
            )
            for result in results
        ],
    )
