
"""Organization-scoped collateral climate and loan exposure reporting.

This service combines:
- Active real-estate collateral records.
- Loan exposure allocations linked to each collateral.
- The latest persisted climate location screening.
- Hazard classifications and screening lifecycle status.

Allocated loan exposure is not an estimate of climate-related financial loss.
Hazard classifications are screening indicators, not property-level engineering
assessments or calibrated probabilities of loss.
"""

import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.models import (
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Collateral,
    Loan,
    LoanCollateral,
)
from ccr.services.climate_screening_lifecycle import (
    assess_climate_screening_lifecycle,
)


ASSESSMENT_NOTICE = (
    "Climate hazard results may represent administrative-area screening. "
    "They are not property-level engineering assessments or financial "
    "loss estimates."
)

ELEVATED_RISK_LEVELS = frozenset({"high", "very_high"})
REQUIRED_CLIMATE_HAZARDS = frozenset(
    {"flood", "coastal", "extreme_heat"}
)


@dataclass(frozen=True)
class ClimateHazardExposure:
    """Latest persisted climate classification for one hazard."""

    hazard: str
    level: str
    source: str
    retrieved_at: object
    assessment_scope: str
    administrative_area: str | None
    administrative_level: str | None
    is_elevated: bool


@dataclass(frozen=True)
class LoanExposureAllocation:
    """Loan exposure allocated to one collateral."""

    loan_id: uuid.UUID
    loan_reference: str
    loan_status: str
    currency: str
    allocated_exposure_amount: Decimal
    outstanding_balance: Decimal
    is_synthetic: bool


@dataclass(frozen=True)
class CollateralClimateExposure:
    """Climate and allocated loan exposure for one collateral."""

    collateral_id: uuid.UUID
    external_reference: str
    property_type: str
    region: str | None
    city: str | None
    is_synthetic: bool
    has_climate_screening: bool
    needs_climate_screening: bool
    location_available: bool
    location_changed_since_screening: bool
    last_screened_at: object | None
    screening_is_synthetic: bool | None
    hazards: tuple[ClimateHazardExposure, ...]
    loan_allocations: tuple[LoanExposureAllocation, ...]
    allocated_exposure_by_currency: dict[str, Decimal] = field(
        default_factory=dict
    )
    has_elevated_climate_hazard: bool = False


@dataclass(frozen=True)
class CollateralClimateExposureReport:
    """Organization-level collateral climate exposure report."""

    organization_id: uuid.UUID
    collateral_count: int
    screened_collateral_count: int
    collaterals_needing_screening: int
    allocated_exposure_by_currency: dict[str, Decimal]
    items: tuple[CollateralClimateExposure, ...]
    assessment_notice: str = ASSESSMENT_NOTICE


def get_collateral_climate_exposure_report(
    db: Session,
    *,
    organization_id: uuid.UUID,
) -> CollateralClimateExposureReport:
    """Build a read-only climate and allocated-loan exposure report.

    Only active collateral belonging to the requested organization is included.
    The latest screening is selected independently for each collateral.
    Loan allocations are grouped by currency; different currencies are never
    added together.

    No provider calls or database writes are performed.
    """

    collateral_statement = (
        select(Collateral)
        .where(
            Collateral.organization_id == organization_id,
            Collateral.is_archived.is_(False),
        )
        .order_by(
            Collateral.external_ref.asc(),
            Collateral.id.asc(),
        )
    )

    collaterals = db.scalars(collateral_statement).all()

    if not collaterals:
        return CollateralClimateExposureReport(
            organization_id=organization_id,
            collateral_count=0,
            screened_collateral_count=0,
            collaterals_needing_screening=0,
            allocated_exposure_by_currency={},
            items=(),
        )

    collateral_ids = [item.id for item in collaterals]

    screening_statement = (
        select(ClimateLocationScreening)
        .where(
            ClimateLocationScreening.organization_id == organization_id,
            ClimateLocationScreening.collateral_id.in_(collateral_ids),
        )
        .order_by(
            ClimateLocationScreening.screened_at.desc(),
            ClimateLocationScreening.id.desc(),
        )
    )

    screenings = db.scalars(screening_statement).all()

    latest_screening_by_collateral = {}

    for screening in screenings:
        latest_screening_by_collateral.setdefault(
            screening.collateral_id,
            screening,
        )

    latest_screening_ids = [
        screening.id
        for screening in latest_screening_by_collateral.values()
    ]

    hazards_by_collateral: dict[
        uuid.UUID, list[ClimateHazardExposure]
    ] = {
        collateral_id: []
        for collateral_id in collateral_ids
    }

    if latest_screening_ids:
        hazard_statement = (
            select(ClimateLocationHazardResult)
            .where(
                ClimateLocationHazardResult.organization_id
                == organization_id,
                ClimateLocationHazardResult.screening_id.in_(
                    latest_screening_ids
                ),
            )
            .order_by(
                ClimateLocationHazardResult.hazard.asc(),
                ClimateLocationHazardResult.id.asc(),
            )
        )

        hazard_results = db.scalars(hazard_statement).all()

        screening_to_collateral = {
            screening.id: screening.collateral_id
            for screening in latest_screening_by_collateral.values()
        }

        for result in hazard_results:
            collateral_id = screening_to_collateral.get(
                result.screening_id
            )

            if collateral_id is None:
                continue

            hazards_by_collateral[collateral_id].append(
                ClimateHazardExposure(
                    hazard=result.hazard,
                    level=result.level,
                    source=result.source,
                    retrieved_at=result.retrieved_at,
                    assessment_scope=result.assessment_scope,
                    administrative_area=result.administrative_area,
                    administrative_level=result.administrative_level,
                    is_elevated=(
                        result.level in ELEVATED_RISK_LEVELS
                    ),
                )
            )

    allocation_statement = (
        select(LoanCollateral, Loan)
        .join(
            Loan,
            (Loan.id == LoanCollateral.loan_id)
            & (Loan.organization_id == LoanCollateral.organization_id),
        )
        .where(
            LoanCollateral.organization_id == organization_id,
            LoanCollateral.collateral_id.in_(collateral_ids),
        )
        .order_by(
            LoanCollateral.collateral_id.asc(),
            Loan.external_ref.asc(),
            Loan.id.asc(),
        )
    )

    allocation_rows = db.execute(allocation_statement).all()

    allocations_by_collateral: dict[
        uuid.UUID, list[LoanExposureAllocation]
    ] = {
        collateral_id: []
        for collateral_id in collateral_ids
    }

    for allocation, loan in allocation_rows:
        allocations_by_collateral[allocation.collateral_id].append(
            LoanExposureAllocation(
                loan_id=loan.id,
                loan_reference=loan.external_ref,
                loan_status=loan.status,
                currency=loan.currency,
                allocated_exposure_amount=Decimal(
                    str(allocation.allocated_exposure_amount)
                ),
                outstanding_balance=Decimal(
                    str(loan.outstanding_balance)
                ),
                is_synthetic=bool(loan.is_synthetic),
            )
        )

    report_items = []
    report_totals_by_currency: dict[str, Decimal] = {}
    screened_count = 0
    needs_screening_count = 0

    for collateral in collaterals:
        latest_screening = latest_screening_by_collateral.get(
            collateral.id
        )

        lifecycle = assess_climate_screening_lifecycle(
            collateral=collateral,
            latest_screening=latest_screening,
        )

        if lifecycle.has_screening:
            screened_count += 1

        collateral_allocations = tuple(
            allocations_by_collateral[collateral.id]
        )

        collateral_totals_by_currency: dict[str, Decimal] = {}

        for allocation in collateral_allocations:
            amount = allocation.allocated_exposure_amount
            currency = allocation.currency

            collateral_totals_by_currency[currency] = (
                collateral_totals_by_currency.get(
                    currency,
                    Decimal("0.00"),
                )
                + amount
            )

            report_totals_by_currency[currency] = (
                report_totals_by_currency.get(
                    currency,
                    Decimal("0.00"),
                )
                + amount
            )

        collateral_hazards = tuple(
            hazards_by_collateral[collateral.id]
        )
        available_hazards = {
            hazard.hazard
            for hazard in collateral_hazards
        }
        needs_climate_screening = (
            lifecycle.needs_screening
            or not REQUIRED_CLIMATE_HAZARDS.issubset(
                available_hazards
            )
        )
        if needs_climate_screening:
            needs_screening_count += 1

        report_items.append(
            CollateralClimateExposure(
                collateral_id=collateral.id,
                external_reference=collateral.external_ref,
                property_type=collateral.property_type,
                region=collateral.region,
                city=collateral.city,
                is_synthetic=bool(collateral.is_synthetic),
                has_climate_screening=lifecycle.has_screening,
                needs_climate_screening=needs_climate_screening,
                location_available=lifecycle.location_available,
                location_changed_since_screening=(
                    lifecycle.location_changed_since_last_screening
                ),
                last_screened_at=lifecycle.last_screened_at,
                screening_is_synthetic=(
                    bool(latest_screening.is_synthetic)
                    if latest_screening is not None
                    else None
                ),
                hazards=collateral_hazards,
                loan_allocations=collateral_allocations,
                allocated_exposure_by_currency=(
                    collateral_totals_by_currency
                ),
                has_elevated_climate_hazard=any(
                    hazard.is_elevated
                    for hazard in collateral_hazards
                ),
            )
        )

    return CollateralClimateExposureReport(
        organization_id=organization_id,
        collateral_count=len(report_items),
        screened_collateral_count=screened_count,
        collaterals_needing_screening=needs_screening_count,
        allocated_exposure_by_currency=report_totals_by_currency,
        items=tuple(report_items),
    )
