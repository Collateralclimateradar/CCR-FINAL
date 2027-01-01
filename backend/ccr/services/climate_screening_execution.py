"""Screen one collateral and save the results with their audit event.

Used by both single screenings and portfolio runs, so the same completeness,
location and transaction guarantees always apply.
"""

import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from math import isclose

from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.models import (
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Collateral,
)
from ccr.services.audit import record_audit_event
from ccr.services.climate_data_provider import (
    STATED_AREA_LEVEL,
    ClimateHazard,
    ClimateHazardResult,
)
from ccr.services.climate_location_screening import (
    COORDINATE_TOLERANCE,
    DEFAULT_HAZARDS,
    CollateralScreeningError,
    CollateralScreeningNotFoundError,
    screen_collateral_location,
)
from ccr.services.uae_places import stated_emirate


class CollateralLocationChangedError(CollateralScreeningError):
    """The collateral moved while the provider was being called."""


def _same_location(
    collateral: Collateral,
    result: ClimateHazardResult,
) -> bool:
    if (
        result.administrative_level == STATED_AREA_LEVEL
        and stated_emirate(collateral.region, collateral.country_code)
        != result.administrative_area
    ):
        return False

    return all(
        stored is not None
        and isclose(
            float(stored),
            returned,
            rel_tol=0.0,
            abs_tol=COORDINATE_TOLERANCE,
        )
        for stored, returned in (
            (collateral.latitude, result.latitude),
            (collateral.longitude, result.longitude),
        )
    )


def execute_climate_screening(
    db: Session,
    *,
    organization_id: uuid.UUID,
    collateral_id: uuid.UUID,
    provider,
    actor_user_id: uuid.UUID | None,
    hazards: tuple[ClimateHazard, ...] = DEFAULT_HAZARDS,
    run_id: uuid.UUID | None = None,
    before_commit: (
        Callable[[ClimateLocationScreening, list[ClimateHazardResult]], None]
        | None
    ) = None,
) -> tuple[ClimateLocationScreening, list[ClimateHazardResult]]:
    """Call the provider, then persist results and audit atomically.

    ``before_commit`` runs inside the same transaction. If it raises, nothing
    is saved.
    """

    results = screen_collateral_location(
        db,
        organization_id=organization_id,
        collateral_id=collateral_id,
        provider=provider,
        hazards=hazards,
    )

    screened_at = datetime.now(timezone.utc)

    try:
        # Refresh and lock the collateral row after the provider call.
        # PostgreSQL holds this lock until the transaction ends.
        collateral = db.execute(
            select(Collateral)
            .where(
                Collateral.id == collateral_id,
                Collateral.organization_id == organization_id,
                Collateral.is_archived.is_(False),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()

        if collateral is None:
            raise CollateralScreeningNotFoundError(
                "Collateral not found for this organization."
            )

        # Reject results if the collateral location changed during
        # the external provider request.
        if not results or not all(
            _same_location(collateral, result) for result in results
        ):
            raise CollateralLocationChangedError(
                "Collateral location changed during screening. "
                "Please retry the screening."
            )

        screening = ClimateLocationScreening(
            organization_id=organization_id,
            collateral_id=collateral.id,
            latitude=collateral.latitude,
            longitude=collateral.longitude,
            screened_at=screened_at,
            retrieved_at=max(result.retrieved_at for result in results),
            is_synthetic=collateral.is_synthetic,
        )
        db.add(screening)
        db.flush()

        for result in results:
            db.add(
                ClimateLocationHazardResult(
                    organization_id=organization_id,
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
            )

        after_data = {
            "provider": provider.name,
            "sources": sorted({result.source for result in results}),
            "screening_id": str(screening.id),
            "hazards_requested": [hazard.value for hazard in hazards],
            "result_count": len(results),
            "assessment_scopes": sorted(
                {result.assessment_scope for result in results}
            ),
            "administrative_levels": sorted(
                {
                    result.administrative_level
                    for result in results
                    if result.administrative_level
                }
            ),
            "screened_at": screened_at.isoformat(),
            "is_synthetic": collateral.is_synthetic,
        }

        if run_id is not None:
            after_data["run_id"] = str(run_id)

        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="collateral.climate_location_screened",
            entity_type="collateral",
            entity_id=collateral.id,
            after_data=after_data,
        )

        if before_commit is not None:
            db.flush()
            before_commit(screening, results)

        db.commit()

    except Exception:
        db.rollback()
        raise

    return screening, results
