
"""Pydantic response schemas for collateral climate exposure reporting."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict


class ClimateHazardExposureRead(BaseModel):
    """One hazard classification from the latest saved screening."""

    model_config = ConfigDict(from_attributes=True)

    hazard: str
    level: str
    source: str
    retrieved_at: datetime
    assessment_scope: str
    administrative_area: str | None
    administrative_level: str | None
    is_elevated: bool
    raw_category: str | None


class LoanExposureAllocationRead(BaseModel):
    """Loan exposure allocated to one collateral."""

    model_config = ConfigDict(from_attributes=True)

    loan_id: uuid.UUID
    loan_reference: str
    loan_status: str
    currency: str
    allocated_exposure_amount: Decimal
    outstanding_balance: Decimal
    is_synthetic: bool


class CollateralCreditLinkageRead(BaseModel):
    """Recorded valuation and currency-safe credit linkage."""

    model_config = ConfigDict(from_attributes=True)

    status: str
    currency: str | None
    valuation_amount: Decimal | None
    valuation_currency: str | None
    valuation_date: date | None
    valuation_is_synthetic: bool | None
    allocated_exposure_amount: Decimal | None
    exposure_to_value_pct: Decimal | None
    collateral_coverage_multiple: Decimal | None


class CollateralClimateExposureRead(BaseModel):
    """Climate, valuation, and loan exposure details for one collateral."""

    model_config = ConfigDict(from_attributes=True)

    collateral_id: uuid.UUID
    external_reference: str
    property_type: str
    region: str | None
    city: str | None
    latitude: Decimal | None
    longitude: Decimal | None
    is_synthetic: bool

    has_climate_screening: bool
    needs_climate_screening: bool
    location_available: bool
    location_changed_since_screening: bool
    last_screened_at: datetime | None
    screening_is_synthetic: bool | None
    screening_freshness: str
    screening_age_days: int | None
    missing_hazards: list[str]
    location_review: Literal["outside_coverage", "emirate_mismatch"] | None

    hazards: list[ClimateHazardExposureRead]
    loan_allocations: list[LoanExposureAllocationRead]
    credit_linkage: CollateralCreditLinkageRead

    allocated_exposure_by_currency: dict[str, Decimal]
    has_elevated_climate_hazard: bool


class CollateralClimateExposureReportRead(BaseModel):
    """Organization-level collateral climate exposure report."""

    model_config = ConfigDict(from_attributes=True)

    organization_id: uuid.UUID
    collateral_count: int
    screened_collateral_count: int
    collaterals_needing_screening: int
    complete_screening_count: int
    incomplete_screening_count: int
    allocated_exposure_by_currency: dict[str, Decimal]
    items: list[CollateralClimateExposureRead]
    assessment_notice: str


class ConcentrationGroupRead(BaseModel):
    """Climate and loan exposure of one region, city or property type."""

    model_config = ConfigDict(from_attributes=True)

    name: str | None
    collateral_count: int
    screened_collateral_count: int
    elevated_collateral_count: int
    allocated_exposure_by_currency: dict[str, Decimal]
    elevated_exposure_by_currency: dict[str, Decimal]
    exposure_share_pct_by_currency: dict[str, Decimal]
    hazard_levels: dict[str, dict[str, int]]


class ConcentrationReportRead(BaseModel):
    """Portfolio concentration for one grouping."""

    model_config = ConfigDict(from_attributes=True)

    group_by: str
    collateral_count: int
    allocated_exposure_by_currency: dict[str, Decimal]
    groups: list[ConcentrationGroupRead]
    assessment_notice: str
