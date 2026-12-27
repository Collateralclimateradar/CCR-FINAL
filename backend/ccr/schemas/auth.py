
"""Data shapes for login."""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool

Email = Annotated[
    EmailStr,
    Field(min_length=3, max_length=320),
]


Code = Annotated[str, Field(min_length=1, max_length=32)]


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    # Upper limit stops oversized passwords from being used to slow the server down.
    password: str = Field(min_length=1, max_length=256)
    # From the authenticator app, or a recovery code.
    code: Code | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(gt=0)


class CurrentUser(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    email: Email
    full_name: str
    role: str
    organization_name: str
    must_change_password: bool
    mfa_available: bool
    mfa_enabled: bool
    mfa_setup_required: bool
    recovery_codes_left: int


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class TwoStepSetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=256)


class TwoStepSetup(BaseModel):
    """Shown once, to add the account to an authenticator app."""

    secret: str
    uri: str
    qr: str


class TwoStepEnableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Code


class TwoStepEnabled(TokenResponse):
    """The recovery codes are shown once. Only their hashes are stored."""

    recovery_codes: list[str]


class TwoStepDisableRequest(TwoStepSetupRequest):
    code: Code


class SignInPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    require_two_step: StrictBool
