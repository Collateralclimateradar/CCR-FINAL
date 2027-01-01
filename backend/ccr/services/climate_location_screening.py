
"""Run a geographic climate screening for one bank collateral."""

import uuid
from math import isclose

from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.models.collateral import Collateral
from ccr.services.climate_data_provider import (
    ClimateDataNotCoveredError,
    ClimateDataValidationError,
    ClimateHazard,
    ClimateHazardResult,
    validate_coordinates,
    validate_provider_result,
)
from ccr.services.uae_places import stated_emirate


DEFAULT_HAZARDS = (
    ClimateHazard.FLOOD,
    ClimateHazard.COASTAL,
    ClimateHazard.EXTREME_HEAT,
)


def find_missing_hazards(hazards) -> list[str]:
    """Return the required hazards that a saved screening does not cover."""

    present = set(hazards)
    return sorted(
        hazard.value
        for hazard in DEFAULT_HAZARDS
        if hazard.value not in present
    )


# Allows minor coordinate rounding by external providers.
COORDINATE_TOLERANCE = 0.000001


class CollateralScreeningError(ValueError):
    """Base error for collateral location screening."""


class CollateralScreeningNotFoundError(CollateralScreeningError):
    """Raised when collateral is not found in the organization."""


class CollateralLocationMissingError(CollateralScreeningError):
    """Raised when collateral has no complete geographic coordinates."""


def _is_in_written_emirate(
    collateral: Collateral,
    results: list[ClimateHazardResult],
) -> bool:
    """Tell whether the record names no other emirate than the point's."""

    written = stated_emirate(collateral.region, collateral.country_code)
    return written is None or all(
        result.administrative_area == written for result in results
    )


def screen_collateral_location(
    db: Session,
    *,
    organization_id: uuid.UUID,
    collateral_id: uuid.UUID,
    provider,
    hazards: tuple[ClimateHazard, ...] = DEFAULT_HAZARDS,
) -> list[ClimateHazardResult]:
    """Retrieve complete provider classifications for collateral.

    This service performs geographic screening only. It does not convert
    provider categories into numeric risk scores, estimate financial losses,
    persist assessments, or claim property-level hazard precision.

    A screening is considered valid only when the provider returns exactly
    one valid result for every requested hazard and every result refers
    to the requested collateral coordinates.

    When the coordinates are outside the covered area, the emirate written in
    the record is screened instead, and the results are marked as such.

    A provider may have a more exact result for the point itself. It is used
    only when the record does not name another emirate, because then the
    coordinates may be wrong.
    """

    assess_location = getattr(provider, "assess_location", None)

    if not callable(assess_location):
        raise TypeError(
            "provider must implement a callable assess_location method."
        )

    if not isinstance(hazards, tuple) or any(
        not isinstance(hazard, ClimateHazard)
        for hazard in hazards
    ):
        raise ClimateDataValidationError(
            "hazards must be a tuple of ClimateHazard values."
        )

    if not hazards:
        raise ClimateDataValidationError(
            "At least one climate hazard must be requested."
        )

    if len(set(hazards)) != len(hazards):
        raise ClimateDataValidationError(
            "hazards cannot contain duplicates."
        )

    statement = select(Collateral).where(
        Collateral.id == collateral_id,
        Collateral.organization_id == organization_id,
        Collateral.is_archived.is_(False),
    )

    collateral = db.execute(statement).scalar_one_or_none()

    if collateral is None:
        raise CollateralScreeningNotFoundError(
            "Collateral not found for this organization."
        )

    if collateral.latitude is None or collateral.longitude is None:
        raise CollateralLocationMissingError(
            "Collateral must have both latitude and longitude "
            "before climate screening."
        )

    expected_latitude, expected_longitude = validate_coordinates(
        collateral.latitude,
        collateral.longitude,
    )

    try:
        results = assess_location(
            latitude=expected_latitude,
            longitude=expected_longitude,
            hazards=hazards,
        )
    except ClimateDataNotCoveredError:
        emirate = stated_emirate(collateral.region, collateral.country_code)
        assess_stated_area = getattr(provider, "assess_stated_area", None)

        # Not every source can classify an area by its name.
        if emirate is None or not callable(assess_stated_area):
            raise

        results = assess_stated_area(
            area=emirate,
            latitude=expected_latitude,
            longitude=expected_longitude,
            hazards=hazards,
        )

    else:
        refine_to_point = getattr(provider, "refine_to_point", None)

        if callable(refine_to_point) and _is_in_written_emirate(
            collateral, results
        ):
            results = refine_to_point(
                results,
                latitude=expected_latitude,
                longitude=expected_longitude,
            )

    if not isinstance(results, list):
        raise ClimateDataValidationError(
            "Climate provider must return a list of results."
        )

    validated_results = []
    returned_hazards = set()

    for result in results:
        validated = validate_provider_result(result)

        if validated.hazard not in hazards:
            raise ClimateDataValidationError(
                "Climate provider returned an unrequested hazard."
            )

        if validated.hazard in returned_hazards:
            raise ClimateDataValidationError(
                "Climate provider returned a duplicate hazard."
            )

        result_latitude, result_longitude = validate_coordinates(
            validated.latitude,
            validated.longitude,
        )

        coordinates_match = (
            isclose(
                result_latitude,
                expected_latitude,
                rel_tol=0.0,
                abs_tol=COORDINATE_TOLERANCE,
            )
            and isclose(
                result_longitude,
                expected_longitude,
                rel_tol=0.0,
                abs_tol=COORDINATE_TOLERANCE,
            )
        )

        if not coordinates_match:
            raise ClimateDataValidationError(
                "Climate provider result coordinates do not match "
                "the collateral location."
            )

        returned_hazards.add(validated.hazard)
        validated_results.append(validated)

    missing_hazards = set(hazards) - returned_hazards

    if missing_hazards:
        missing_names = ", ".join(
            sorted(hazard.value for hazard in missing_hazards)
        )
        raise ClimateDataValidationError(
            "Climate provider returned incomplete results. "
            f"Missing hazards: {missing_names}."
        )

    return validated_results
