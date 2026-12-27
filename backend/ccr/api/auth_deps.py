"""Who is calling? Turns a login token into a user, and checks roles.

Everything the caller may see is decided from the database record of the user,
never from values the caller sends.
"""

import logging

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from ccr.core.config import get_settings
from ccr.core.security import (
    AuthNotConfiguredError,
    InvalidTokenError,
    decode_token_identity,
)
from ccr.db.session import get_db
from ccr.models import Organization, User, UserRole
from ccr.services.two_step import setup_required

logger = logging.getLogger(__name__)
bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Not authenticated.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_signed_in_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Return the caller, even if they still have a temporary password."""

    if credentials is None:
        raise _unauthorized()

    try:
        user_id, token_version = decode_token_identity(
            credentials.credentials,
            get_settings(),
        )
    except AuthNotConfiguredError:
        logger.error(
            "Login is not configured: JWT_SECRET is missing or too short."
        )
        raise HTTPException(
            status_code=503,
            detail="Authentication is not configured.",
        )
    except InvalidTokenError:
        raise _unauthorized()

    user = db.get(User, user_id)
    if (
        user is None
        or not user.is_active
        or user.token_version != token_version
    ):
        raise _unauthorized()

    organization = db.get(Organization, user.organization_id)
    if organization is None or not organization.is_active:
        raise _unauthorized()

    return user


def get_settled_user(user: User = Depends(get_signed_in_user)) -> User:
    """Return the caller, once any temporary password has been replaced."""

    if user.must_change_password:
        raise HTTPException(
            status_code=403,
            detail="Password change required.",
        )

    return user


def get_current_user(
    user: User = Depends(get_settled_user),
    db: Session = Depends(get_db),
) -> User:
    """Return the caller, once two-step sign-in is on where it is required."""

    if setup_required(user, db.get(Organization, user.organization_id)):
        raise HTTPException(
            status_code=403,
            detail="Two-step sign-in setup required.",
        )

    return user


def require_roles(*allowed: UserRole):
    """Dependency factory: only users with one of these roles may continue."""

    allowed_values = {role.value for role in allowed}

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_values:
            raise HTTPException(
                status_code=403,
                detail="Not allowed for your role.",
            )
        return user

    return checker


# Platform administrators use the bank tools in their own organization, to try
# them. Every route that writes must also call require_demo_data.
EDITOR_ROLES = (UserRole.ADMIN, UserRole.ANALYST, UserRole.PLATFORM_ADMIN)


def require_demo_data(user: User, *is_synthetic: bool | None) -> None:
    """Keep platform administrators away from real records."""

    if user.role == UserRole.PLATFORM_ADMIN.value and not all(is_synthetic):
        raise HTTPException(
            status_code=403,
            detail=(
                "Platform administrators can work with synthetic demo "
                "data only."
            ),
        )


def require_platform_admin(
    user: User = Depends(get_current_user),
) -> User:
    """Allow only internal CCR platform administrators."""

    if user.role != UserRole.PLATFORM_ADMIN.value:
        raise HTTPException(
            status_code=403,
            detail="Platform administrator access required.",
        )

    return user
