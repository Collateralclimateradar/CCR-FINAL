
"""Pydantic schemas for loan-to-collateral exposure allocations."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


AllocationAmount = Annotated[
    Decimal,
    Field(
        gt=0,
        max_digits=18,
        decimal_places=2,
        allow_inf_nan=False,
    ),
]


class LoanCollateralCreate(BaseModel):
    """Request to allocate part of a loan to a collateral asset."""

    model_config = ConfigDict(extra="forbid")

    collateral_id: uuid.UUID
    allocated_exposure_amount: AllocationAmount


class LoanCollateralUpdate(BaseModel):
    """Request to change an existing allocation amount."""

    model_config = ConfigDict(extra="forbid")

    allocated_exposure_amount: AllocationAmount


class LoanCollateralRead(BaseModel):
    """Allocation record returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    loan_id: uuid.UUID
    collateral_id: uuid.UUID
    allocated_exposure_amount: Decimal
    created_at: datetime
    updated_at: datetime
