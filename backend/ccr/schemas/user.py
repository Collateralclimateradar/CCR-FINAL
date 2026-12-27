"""Data shapes for user management and bank onboarding."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    StringConstraints,
    model_validator,
)

from ccr.schemas.auth import Email
from ccr.schemas.text import CLEANED

Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    CLEANED,
]

# Platform administrators are never created through a bank.
BankRole = Literal["admin", "analyst", "viewer"]


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    full_name: Name
    role: BankRole


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: Name | None = None
    role: BankRole | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def require_a_value(self):
        values = [getattr(self, field) for field in self.model_fields_set]
        if not values or None in values:
            raise ValueError("Provide at least one non-null field")
        return self


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    must_change_password: bool
    mfa_enabled: bool
    created_at: datetime


class UserWithTemporaryPassword(BaseModel):
    """Shown once. The password itself is never stored."""

    user: UserRead
    temporary_password: str


class AdminCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    full_name: Name


class AdminEmail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email


class BankCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    admin_email: Email
    admin_full_name: Name


class BankUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class BankRead(BaseModel):
    id: uuid.UUID
    name: str
    is_active: bool
    created_at: datetime
    active_user_count: int
    is_internal: bool


class BankOnboarded(BaseModel):
    organization: BankRead
    admin: UserWithTemporaryPassword
