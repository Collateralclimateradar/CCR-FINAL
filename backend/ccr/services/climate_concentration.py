"""Group the collateral climate exposure report to show concentration.

Counts and amounts come from the same report the bank sees per collateral.
Currencies are never added together, and a hazard without a current saved
result is counted as "not_screened" rather than as low hazard.
"""

from collections import Counter
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from ccr.services.climate_location_screening import DEFAULT_HAZARDS
from ccr.services.collateral_climate_exposure import (
    CollateralClimateExposure,
    CollateralClimateExposureReport,
)

GroupBy = Literal["region", "city", "property_type"]
NOT_SCREENED = "not_screened"


@dataclass
class ConcentrationGroup:
    """One region, city or property type. The name is None if unrecorded."""

    name: str | None
    collateral_count: int = 0
    screened_collateral_count: int = 0
    elevated_collateral_count: int = 0
    allocated_exposure_by_currency: dict[str, Decimal] = field(
        default_factory=dict
    )
    elevated_exposure_by_currency: dict[str, Decimal] = field(
        default_factory=dict
    )
    exposure_share_pct_by_currency: dict[str, Decimal] = field(
        default_factory=dict
    )
    hazard_levels: dict[str, Counter] = field(
        default_factory=lambda: {
            hazard.value: Counter() for hazard in DEFAULT_HAZARDS
        }
    )


def hazard_levels_of(item: CollateralClimateExposure) -> dict[str, str]:
    """Return a level for every required hazard, or "not_screened"."""

    saved = {hazard.hazard: hazard.level for hazard in item.hazards}
    return {
        hazard.value: saved.get(hazard.value, NOT_SCREENED)
        for hazard in DEFAULT_HAZARDS
    }


def _add_amounts(total: dict[str, Decimal], amounts: dict[str, Decimal]):
    for currency, amount in amounts.items():
        total[currency] = total.get(currency, Decimal("0.00")) + amount


def summarize_concentration(
    report: CollateralClimateExposureReport,
    group_by: GroupBy,
) -> list[ConcentrationGroup]:
    """Summarize collateral and exposure, largest groups first."""

    groups: dict[str | None, ConcentrationGroup] = {}

    for item in report.items:
        # Collapse spacing and letter case: "Dubai" and " dubai " are one place.
        name = " ".join((getattr(item, group_by) or "").split()) or None
        key = name.casefold() if name else None
        group = groups.setdefault(key, ConcentrationGroup(name=name))

        group.collateral_count += 1
        group.screened_collateral_count += item.has_climate_screening
        _add_amounts(
            group.allocated_exposure_by_currency,
            item.allocated_exposure_by_currency,
        )
        if item.has_elevated_climate_hazard:
            group.elevated_collateral_count += 1
            _add_amounts(
                group.elevated_exposure_by_currency,
                item.allocated_exposure_by_currency,
            )
        for hazard, level in hazard_levels_of(item).items():
            group.hazard_levels[hazard][level] += 1

    for group in groups.values():
        group.exposure_share_pct_by_currency = {
            currency: (
                amount / report.allocated_exposure_by_currency[currency] * 100
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            for currency, amount in group.allocated_exposure_by_currency.items()
            if report.allocated_exposure_by_currency[currency] > 0
        }

    return sorted(
        groups.values(),
        key=lambda group: (-group.collateral_count, group.name or "\uffff"),
    )
