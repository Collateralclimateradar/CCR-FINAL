
"""Organization-scoped collateral climate and loan exposure reporting.

This service combines:
- Active real-estate collateral records.
- Loan exposure allocations linked to each collateral.
- The latest persisted climate location screening.
- The latest recorded collateral valuation.
- Currency-safe valuation-to-credit linkage.
- Hazard classifications and screening lifecycle status.

Allocated loan exposure is not an estimate of climate-related financial loss.
Hazard classifications are screening indicators, not property-level engineering
assessments or calibrated probabilities of loss.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import batched
from types import SimpleNamespace

from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from ccr.models import (
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Collateral,
    Loan,
    LoanCollateral,
    Valuation,
)
from ccr.services.climate_credit_linkage import (
    calculate_credit_linkage,
)
from ccr.services.climate_data_provider import STATED_AREA_LEVEL
from ccr.services.climate_location_screening import find_missing_hazards
from ccr.services.climate_screening_lifecycle import (
    assess_climate_screening_lifecycle,
)

from ccr.services.timestamps import as_utc
from ccr.services.uae_places import stated_emirate


ASSESSMENT_NOTICE = (
    "Climate hazard results may represent administrative-area screening. "
    "They are not property-level engineering assessments or financial "
    "loss estimates. Credit linkage compares recorded collateral valuation "
    "with allocated loan exposure only when currencies match."
)

BATCH_SIZE = 1000
ELEVATED_RISK_LEVELS = frozenset({"high", "very_high"})


@dataclass(frozen=True, slots=True)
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
    raw_category: str | None = None


@dataclass(frozen=True, slots=True)
class LoanExposureAllocation:
    """Loan exposure allocated to one collateral."""

    loan_id: uuid.UUID
    loan_reference: str
    loan_status: str
    currency: str
    allocated_exposure_amount: Decimal
    outstanding_balance: Decimal
    is_synthetic: bool


@dataclass(frozen=True, slots=True)
class CollateralCreditLinkage:
    """Recorded valuation and currency-safe credit linkage."""

    status: str
    currency: str | None
    valuation_amount: Decimal | None
    valuation_currency: str | None
    valuation_date: date | None
    valuation_is_synthetic: bool | None
    allocated_exposure_amount: Decimal | None
    exposure_to_value_pct: Decimal | None
    collateral_coverage_multiple: Decimal | None


@dataclass(frozen=True, slots=True)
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
    credit_linkage: CollateralCreditLinkage
    allocated_exposure_by_currency: dict[str, Decimal] = field(
        default_factory=dict
    )
    has_elevated_climate_hazard: bool = False
    screening_freshness: str = "unknown"
    screening_age_days: int | None = None
    missing_hazards: tuple[str, ...] = ()
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    # Why the recorded location needs a review, if it does.
    location_review: str | None = None


@dataclass(frozen=True, slots=True)
class CollateralClimateExposureReport:
    """Organization-level collateral climate exposure report."""

    organization_id: uuid.UUID
    collateral_count: int
    screened_collateral_count: int
    collaterals_needing_screening: int
    allocated_exposure_by_currency: dict[str, Decimal]
    items: tuple[CollateralClimateExposure, ...]
    # Current screenings that cover, or do not cover, every required hazard.
    complete_screening_count: int = 0
    incomplete_screening_count: int = 0
    assessment_notice: str = ASSESSMENT_NOTICE


def _build_credit_linkage(
    *,
    valuation: Valuation | None,
    allocated_exposure_by_currency: dict[str, Decimal],
) -> CollateralCreditLinkage:
    """Build a linkage result without estimating missing financial values."""

    valuation_amount = (
        Decimal(str(valuation.value_amount))
        if valuation is not None
        else None
    )
    valuation_currency = (
        valuation.currency
        if valuation is not None
        else None
    )

    result = calculate_credit_linkage(
        valuation_amount=valuation_amount,
        valuation_currency=valuation_currency,
        allocated_exposure_by_currency=allocated_exposure_by_currency,
    )

    return CollateralCreditLinkage(
        status=result.status,
        currency=result.currency,
        valuation_amount=valuation_amount,
        valuation_currency=valuation_currency,
        valuation_date=(
            valuation.valuation_date
            if valuation is not None
            else None
        ),
        valuation_is_synthetic=(
            bool(valuation.is_synthetic)
            if valuation is not None
            else None
        ),
        allocated_exposure_amount=result.allocated_exposure_amount,
        exposure_to_value_pct=result.exposure_to_value_pct,
        collateral_coverage_multiple=result.collateral_coverage_multiple,
    )


def find_stated_area(results) -> str | None:
    """Return the emirate that was taken from the record, if one was."""

    return next(
        (
            result.administrative_area
            for result in results
            if result.administrative_level == STATED_AREA_LEVEL
        ),
        None,
    )


def _find_location_review(
    collateral: Collateral,
    hazards: tuple[ClimateHazardExposure, ...],
) -> str | None:
    """Say why the coordinates and the written emirate do not agree."""

    if find_stated_area(hazards) is not None:
        return "outside_coverage"

    written = stated_emirate(collateral.region, collateral.country_code)
    located = {
        stated_emirate(hazard.administrative_area, None)
        for hazard in hazards
    } - {None}

    if written is not None and located and written not in located:
        return "emirate_mismatch"

    return None


def get_collateral_climate_exposure_report(
    db: Session,
    *,
    organization_id: uuid.UUID,
    max_age_days: int | None = None,
    collateral_id: uuid.UUID | None = None,
) -> CollateralClimateExposureReport:
    """Build a read-only climate and allocated-loan exposure report.

    Only active collateral belonging to the requested organization is included.
    The latest screening and latest valuation are selected independently for
    each collateral.

    Loan allocations are grouped by currency. Different currencies are never
    added together or compared against a valuation in another currency.

    Valuations are queried only for collateral IDs already scoped to the
    requested organization.

    max_age_days is the organization's screening freshness policy. Without it,
    screenings never expire by age.

    collateral_id limits the report to one collateral.

    No provider calls or database writes are performed.
    """

    # Columns instead of whole records. A portfolio has thousands of them, and
    # each record would be kept in memory several times over.
    collateral_statement = (
        select(
            Collateral.id,
            Collateral.external_ref,
            Collateral.property_type,
            Collateral.country_code,
            Collateral.region,
            Collateral.city,
            Collateral.latitude,
            Collateral.longitude,
            Collateral.is_synthetic,
        )
        .where(
            Collateral.organization_id == organization_id,
            Collateral.is_archived.is_(False),
        )
        .order_by(
            Collateral.external_ref.asc(),
            Collateral.id.asc(),
        )
    )

    def in_scope(column):
        """The one collateral, or all of them."""

        return true() if collateral_id is None else column == collateral_id

    collateral_statement = collateral_statement.where(in_scope(Collateral.id))

    collaterals = db.execute(collateral_statement).all()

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

    # Rank in the database so that only the newest screening and valuation of
    # each collateral are loaded, however long the history grows.
    screening_rank = (
        select(
            ClimateLocationScreening.id,
            ClimateLocationScreening.collateral_id,
            ClimateLocationScreening.latitude,
            ClimateLocationScreening.longitude,
            ClimateLocationScreening.screened_at,
            ClimateLocationScreening.is_synthetic,
            func.row_number()
            .over(
                partition_by=ClimateLocationScreening.collateral_id,
                order_by=(
                    ClimateLocationScreening.screened_at.desc(),
                    ClimateLocationScreening.id.desc(),
                ),
            )
            .label("position"),
        )
        .where(
            ClimateLocationScreening.organization_id == organization_id,
            in_scope(ClimateLocationScreening.collateral_id),
        )
        .subquery()
    )

    latest_screening_by_collateral = {
        screening.collateral_id: screening
        for screening in db.execute(
            select(screening_rank).where(screening_rank.c.position == 1)
        )
    }

    valuation_rank = (
        select(
            Valuation.collateral_id,
            Valuation.value_amount,
            Valuation.currency,
            Valuation.valuation_date,
            Valuation.is_synthetic,
            func.row_number()
            .over(
                partition_by=Valuation.collateral_id,
                order_by=(
                    Valuation.valuation_date.desc(),
                    Valuation.created_at.desc(),
                    Valuation.id.desc(),
                ),
            )
            .label("position"),
        )
        .join(Collateral, Collateral.id == Valuation.collateral_id)
        .where(
            Collateral.organization_id == organization_id,
            in_scope(Valuation.collateral_id),
        )
        .subquery()
    )

    latest_valuation_by_collateral = {
        valuation.collateral_id: valuation
        for valuation in db.execute(
            select(valuation_rank).where(valuation_rank.c.position == 1)
        )
    }

    hazards_by_collateral: dict[
        uuid.UUID, list[ClimateHazardExposure]
    ] = {
        collateral_id: []
        for collateral_id in collateral_ids
    }

    screening_to_collateral = {
        screening.id: screening.collateral_id
        for screening in latest_screening_by_collateral.values()
    }

    # Named screenings, some at a time, are always found through the index.
    # Asked with a subquery, PostgreSQL may compare every result with every
    # screening, above all right after a bank has loaded its first file.
    for screening_ids in batched(screening_to_collateral, BATCH_SIZE):
        hazard_statement = (
            select(
                ClimateLocationHazardResult.screening_id,
                ClimateLocationHazardResult.hazard,
                ClimateLocationHazardResult.level,
                ClimateLocationHazardResult.source,
                ClimateLocationHazardResult.retrieved_at,
                ClimateLocationHazardResult.assessment_scope,
                ClimateLocationHazardResult.administrative_area,
                ClimateLocationHazardResult.administrative_level,
                ClimateLocationHazardResult.raw_category,
            )
            .where(
                ClimateLocationHazardResult.organization_id
                == organization_id,
                ClimateLocationHazardResult.screening_id.in_(screening_ids),
            )
            .order_by(
                ClimateLocationHazardResult.hazard.asc(),
                ClimateLocationHazardResult.id.asc(),
            )
        )

        for result in db.execute(hazard_statement):
            hazards = hazards_by_collateral.get(
                screening_to_collateral[result.screening_id]
            )

            # Archived collateral keeps its history but is not reported.
            if hazards is None:
                continue

            hazards.append(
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
                    raw_category=result.raw_category,
                )
            )

    allocations = db.execute(
        select(
            LoanCollateral.collateral_id,
            LoanCollateral.loan_id,
            LoanCollateral.allocated_exposure_amount,
        ).where(
            LoanCollateral.organization_id == organization_id,
            in_scope(LoanCollateral.collateral_id),
        )
    ).all()

    amounts_by_loan: dict[uuid.UUID, list] = {}

    for allocation in allocations:
        amounts_by_loan.setdefault(allocation.loan_id, []).append(allocation)

    # Read on their own and linked here, for the reason given above.
    loan_statement = (
        select(
            Loan.id,
            Loan.external_ref,
            Loan.status,
            Loan.currency,
            Loan.outstanding_balance,
            Loan.is_synthetic,
        )
        .where(
            Loan.organization_id == organization_id,
            true() if collateral_id is None else Loan.id.in_(amounts_by_loan),
        )
        .order_by(Loan.external_ref.asc(), Loan.id.asc())
    )

    allocations_by_collateral: dict[
        uuid.UUID, list[LoanExposureAllocation]
    ] = {
        collateral_id: []
        for collateral_id in collateral_ids
    }

    for loan in db.execute(loan_statement):
        for allocation in amounts_by_loan.get(loan.id, ()):
            if allocation.collateral_id not in allocations_by_collateral:
                continue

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
    complete_count = 0
    incomplete_count = 0

    for collateral in collaterals:
        latest_screening = latest_screening_by_collateral.get(
            collateral.id
        )

        collateral_hazards = tuple(
            hazards_by_collateral[collateral.id]
        )

        lifecycle = assess_climate_screening_lifecycle(
            collateral=collateral,
            latest_screening=(
                SimpleNamespace(
                    latitude=latest_screening.latitude,
                    longitude=latest_screening.longitude,
                    screened_at=as_utc(latest_screening.screened_at),
                    stated_area=find_stated_area(collateral_hazards),
                )
                if latest_screening is not None
                else None
            ),
            max_age_days=max_age_days,
        )

        if lifecycle.has_screening:
            screened_count += 1

        if lifecycle.needs_screening:
            needs_screening_count += 1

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

        credit_linkage = _build_credit_linkage(
            valuation=latest_valuation_by_collateral.get(collateral.id),
            allocated_exposure_by_currency=collateral_totals_by_currency,
        )

        missing_hazards = tuple(
            find_missing_hazards(hazard.hazard for hazard in collateral_hazards)
        )

        if lifecycle.has_screening:
            if missing_hazards:
                incomplete_count += 1
            elif not lifecycle.needs_screening:
                complete_count += 1

        report_items.append(
            CollateralClimateExposure(
                collateral_id=collateral.id,
                external_reference=collateral.external_ref,
                property_type=collateral.property_type,
                region=collateral.region,
                city=collateral.city,
                is_synthetic=bool(collateral.is_synthetic),
                has_climate_screening=lifecycle.has_screening,
                needs_climate_screening=lifecycle.needs_screening,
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
                credit_linkage=credit_linkage,
                allocated_exposure_by_currency=(
                    collateral_totals_by_currency
                ),
                has_elevated_climate_hazard=any(
                    hazard.is_elevated
                    for hazard in collateral_hazards
                ),
                screening_freshness=lifecycle.freshness_status,
                screening_age_days=lifecycle.screening_age_days,
                missing_hazards=missing_hazards,
                latitude=collateral.latitude,
                longitude=collateral.longitude,
                location_review=(
                    None
                    if lifecycle.location_changed_since_last_screening
                    else _find_location_review(collateral, collateral_hazards)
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
        complete_screening_count=complete_count,
        incomplete_screening_count=incomplete_count,
    )
