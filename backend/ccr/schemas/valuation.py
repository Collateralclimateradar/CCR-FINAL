
"""Data shapes for valuations."""

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from ccr.schemas.text import CLEANED


Source = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=100,
    ),
    CLEANED,
]

ValuationAmount = Annotated[
    Decimal,
    Field(
        ge=0,
        max_digits=18,
        decimal_places=2,
        allow_inf_nan=False,
    ),
]


class ValuationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value_amount: ValuationAmount
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    valuation_date: date
    source: Source | None = None

    # Required on purpose: the sender must say if the record is synthetic.
    is_synthetic: bool

    @field_validator("valuation_date")
    @classmethod
    def reject_future_dates(cls, value):
        # One day of tolerance covers time zones ahead of UTC, like the UAE.
        if value > datetime.now(timezone.utc).date() + timedelta(days=1):
            raise ValueError("The valuation date cannot be in the future")
        return value


class ValuationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    collateral_id: uuid.UUID
    value_amount: Decimal
    currency: str
    valuation_date: date
    source: str | None
    is_synthetic: bool
    created_at: datetime
