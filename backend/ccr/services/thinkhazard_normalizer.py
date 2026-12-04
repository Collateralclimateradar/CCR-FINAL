
"""Normalize ThinkHazard classifications into CCR climate results.

Data provenance:
- source identifies the external provider.
- retrieved_at records when CCR retrieved the response.
- retrieved_at does not represent the provider's publication
  date or the date when its underlying hazard data was updated.
- ThinkHazard classifications are administrative-area screening
  information, not parcel-level engineering assessments.
"""

import re
from datetime import datetime, timezone

from ccr.services.climate_data_provider import (
    ClimateHazard,
    ClimateHazardResult,
    ClimateDataValidationError,
    HazardLevel,
    validate_coordinates,
    validate_provider_result,
)


SOURCE_NAME = "thinkhazard"

_DIVISION_CODE_PATTERN = re.compile(r"^[A-Z]{3}[A-Z0-9-]{0,29}$")

HAZARD_MAPPING = {
    "FL": ClimateHazard.FLOOD,
    "UF": ClimateHazard.FLOOD,
    "CF": ClimateHazard.COASTAL,
    "EH": ClimateHazard.EXTREME_HEAT,
}

LEVEL_MAPPING = {
    "VLO": HazardLevel.LOW,
    "LOW": HazardLevel.LOW,
    "MED": HazardLevel.MODERATE,
    "HIG": HazardLevel.HIGH,
    "VHI": HazardLevel.VERY_HIGH,
}

LEVEL_RANK = {
    HazardLevel.LOW: 1,
    HazardLevel.MODERATE: 2,
    HazardLevel.HIGH: 3,
    HazardLevel.VERY_HIGH: 4,
    HazardLevel.UNKNOWN: 0,
}


class ThinkHazardNormalizationError(Exception):
    """Raised when ThinkHazard data cannot be normalized safely."""


def _validate_division_code(division_code: int | str) -> int | str:
    """Accept legacy numeric IDs and modern provider string codes."""

    if isinstance(division_code, bool):
        raise ThinkHazardNormalizationError(
            "division_code must be a positive integer or valid provider code."
        )

    if isinstance(division_code, int):
        if division_code > 0:
            return division_code

    elif isinstance(division_code, str):
        if _DIVISION_CODE_PATTERN.fullmatch(division_code):
            return division_code

    raise ThinkHazardNormalizationError(
        "division_code must be a positive integer or valid provider code."
    )


def normalize_thinkhazard_results(
    payload: list[dict],
    *,
    division_code: int | str,
    latitude: float,
    longitude: float,
    retrieved_at: datetime | None = None,
    hazards: tuple[ClimateHazard, ...] | None = None,
    administrative_area: str | None = None,
    administrative_level: str | None = None,
) -> list[ClimateHazardResult]:
    """Convert ThinkHazard classifications into explicitly scoped results.

    ThinkHazard classifications are administrative-area screening results.
    Missing requested hazards are represented as UNKNOWN, never as no risk.

    retrieved_at records the time CCR received the provider response.
    It must not be interpreted as the publication or source-data update date.
    """

    code = _validate_division_code(division_code)

    try:
        lat, lon = validate_coordinates(latitude, longitude)
    except ClimateDataValidationError as exc:
        raise ThinkHazardNormalizationError(str(exc)) from exc

    if not isinstance(payload, list):
        raise ThinkHazardNormalizationError(
            "ThinkHazard payload must be a list."
        )

    # This is the retrieval timestamp, not the provider's data publication date.
    if retrieved_at is None:
        retrieved_at = datetime.now(timezone.utc)

    if not isinstance(retrieved_at, datetime):
        raise ThinkHazardNormalizationError(
            "retrieved_at must be a datetime."
        )

    if (administrative_area is None) != (administrative_level is None):
        raise ThinkHazardNormalizationError(
            "Administrative area and level must be provided together."
        )

    if administrative_area is not None:
        if (
            not isinstance(administrative_area, str)
            or not administrative_area.strip()
        ):
            raise ThinkHazardNormalizationError(
                "administrative_area must be a non-empty string."
            )

    if administrative_level is not None:
        if (
            not isinstance(administrative_level, str)
            or not administrative_level.strip()
        ):
            raise ThinkHazardNormalizationError(
                "administrative_level must be a non-empty string."
            )

    if hazards is None:
        requested_hazards = set(ClimateHazard)
    else:
        if not isinstance(hazards, tuple) or any(
            not isinstance(item, ClimateHazard) for item in hazards
        ):
            raise ThinkHazardNormalizationError(
                "hazards must be a tuple of ClimateHazard values."
            )
        requested_hazards = set(hazards)

    aggregated = {}

    for item in payload:
        if not isinstance(item, dict):
            raise ThinkHazardNormalizationError(
                "Each hazard entry must be an object."
            )

        hazard_type = item.get("hazardtype")
        hazard_level = item.get("hazardlevel")

        if not isinstance(hazard_type, dict) or not isinstance(
            hazard_level, dict
        ):
            raise ThinkHazardNormalizationError(
                "Each entry must contain hazardtype and hazardlevel objects."
            )

        mnemonic = hazard_type.get("mnemonic")
        level_mnemonic = hazard_level.get("mnemonic")

        if not isinstance(mnemonic, str):
            raise ThinkHazardNormalizationError(
                "Hazard mnemonic is missing."
            )

        if not isinstance(level_mnemonic, str):
            raise ThinkHazardNormalizationError(
                "Hazard level mnemonic is missing."
            )

        normalized_hazard = HAZARD_MAPPING.get(mnemonic)

        if normalized_hazard is None:
            continue

        if normalized_hazard not in requested_hazards:
            continue

        normalized_level = LEVEL_MAPPING.get(level_mnemonic)

        if normalized_level is None:
            raise ThinkHazardNormalizationError(
                f"Unsupported ThinkHazard level: {level_mnemonic}"
            )

        raw_category = hazard_level.get("title")
        if not isinstance(raw_category, str) or not raw_category.strip():
            raw_category = level_mnemonic

        current = aggregated.get(normalized_hazard)

        if current is None:
            aggregated[normalized_hazard] = {
                "level": normalized_level,
                "raw_category": raw_category,
                "mnemonics": [mnemonic],
            }
            continue

        # Keep every source mnemonic, even when a higher level replaces
        # the previously selected classification.
        if mnemonic not in current["mnemonics"]:
            current["mnemonics"].append(mnemonic)

        # The normalized result always uses the highest reported level.
        if LEVEL_RANK[normalized_level] > LEVEL_RANK[current["level"]]:
            current["level"] = normalized_level
            current["raw_category"] = raw_category

    # A missing source classification is unknown, not evidence of low risk.
    for hazard in ClimateHazard:
        if hazard in requested_hazards and hazard not in aggregated:
            aggregated[hazard] = {
                "level": HazardLevel.UNKNOWN,
                "raw_category": "Not reported by ThinkHazard",
                "mnemonics": [],
            }

    results = []

    for hazard, data in aggregated.items():
        mnemonics = data["mnemonics"]

        reference_url = (
            f"https://thinkhazard.org/en/report/"
            f"{code}/{','.join(mnemonics)}"
            if mnemonics
            else None
        )

        result = ClimateHazardResult(
            source=SOURCE_NAME,
            hazard=hazard,
            level=data["level"],
            retrieved_at=retrieved_at,
            latitude=lat,
            longitude=lon,
            raw_category=data["raw_category"],
            reference_url=reference_url,
            assessment_scope=(
                "administrative_area"
                if administrative_area is not None
                else "unspecified"
            ),
            administrative_area=administrative_area,
            administrative_level=administrative_level,
        )

        results.append(validate_provider_result(result))

    return results
