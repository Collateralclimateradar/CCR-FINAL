"""Pydantic schemas for collateral records."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from ccr.schemas.text import CLEANED


Ref = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    CLEANED,
]

PropertyType = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=50),
    CLEANED,
]

Place = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    CLEANED,
]

OwnerReference = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    CLEANED,
]

Description = Annotated[str, StringConstraints(max_length=5000), CLEANED]

FloodZone = Annotated[int, Field(ge=1, le=5)]


class CollateralCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_ref: Ref
    owner_reference: OwnerReference | None = None
    property_type: PropertyType
    description: Description | None = None
    country_code: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    region: Place | None = None
    city: Place | None = None

    latitude: Decimal | None = Field(
        default=None,
        ge=-90,
        le=90,
        max_digits=9,
        decimal_places=6,
    )
    longitude: Decimal | None = Field(
        default=None,
        ge=-180,
        le=180,
        max_digits=9,
        decimal_places=6,
    )

    # The flood zones that the bank uses, from 1 to 5. CCR never guesses them.
    storm_surge_zone: FloodZone | None = None
    rainfall_flood_zone: FloodZone | None = None

    is_synthetic: bool

    @model_validator(mode="after")
    def coordinates_together(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError(
                "latitude and longitude must be provided together"
            )
        return self


class CollateralUpdate(BaseModel):
    """Fields allowed in a partial collateral update."""

    model_config = ConfigDict(extra="forbid")

    external_ref: Ref | None = None
    owner_reference: OwnerReference | None = None
    property_type: PropertyType | None = None
    description: Description | None = None
    country_code: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    region: Place | None = None
    city: Place | None = None

    latitude: Decimal | None = Field(
        default=None,
        ge=-90,
        le=90,
        max_digits=9,
        decimal_places=6,
    )
    longitude: Decimal | None = Field(
        default=None,
        ge=-180,
        le=180,
        max_digits=9,
        decimal_places=6,
    )

    storm_surge_zone: FloodZone | None = None
    rainfall_flood_zone: FloodZone | None = None

    is_synthetic: bool | None = None

    # Optional version check: the updated_at value the caller last read.
    expected_updated_at: datetime | None = None

    @field_validator(
        "external_ref",
        "property_type",
        "is_synthetic",
        mode="before",
    )
    @classmethod
    def reject_null_for_required_fields(cls, value):
        if value is None:
            raise ValueError("This field cannot be null")
        return value


class CollateralRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    external_ref: str
    owner_reference: str | None
    property_type: str
    description: str | None
    country_code: str | None
    region: str | None
    city: str | None
    latitude: Decimal | None
    longitude: Decimal | None
    storm_surge_zone: int | None
    rainfall_flood_zone: int | None
    is_synthetic: bool
    is_archived: bool
    created_at: datetime
    updated_at: datetime
