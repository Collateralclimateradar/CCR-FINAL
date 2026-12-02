
"""Pydantic response schemas for collateral climate exposure reporting."""

import uuid
from datetime import datetime
from decimal import Decimal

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


class CollateralClimateExposureRead(BaseModel):
    """Climate and loan exposure details for one collateral."""

    model_config = ConfigDict(from_attributes=True)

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
    last_screened_at: datetime | None
    screening_is_synthetic: bool | None

    hazards: list[ClimateHazardExposureRead]
    loan_allocations: list[LoanExposureAllocationRead]

    allocated_exposure_by_currency: dict[str, Decimal]
    has_elevated_climate_hazard: bool


class CollateralClimateExposureReportRead(BaseModel):
    """Organization-level collateral climate exposure report."""

    model_config = ConfigDict(from_attributes=True)

    organization_id: uuid.UUID
    collateral_count: int
    screened_collateral_count: int
    collaterals_needing_screening: int
    allocated_exposure_by_currency: dict[str, Decimal]
    items: list[CollateralClimateExposureRead]
    assessment_notice: str
