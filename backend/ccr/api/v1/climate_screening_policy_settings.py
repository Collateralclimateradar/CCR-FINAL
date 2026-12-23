"""Bank-admin API for climate screening freshness policy settings."""

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy.orm import Session

from ccr.api.auth_deps import require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import Organization, User, UserRole
from ccr.services.audit import record_audit_event


router = APIRouter(
    prefix="/organizations/{organization_id}",
    tags=["climate-screening-policy"],
)


# Ten years. Larger values are input mistakes and overflow the column.
MAX_AGE_LIMIT_DAYS = 3650


class ClimateScreeningPolicyUpdate(BaseModel):
    """Validated organization-specific screening freshness policy."""

    model_config = ConfigDict(extra="forbid")

    max_age_days: StrictInt | None = Field(default=None, ge=1, le=MAX_AGE_LIMIT_DAYS)


class ClimateScreeningPolicyRead(BaseModel):
    """Persisted screening freshness policy."""

    organization_id: uuid.UUID
    max_age_days: int | None


@router.get(
    "/climate-screening-policy",
    response_model=ClimateScreeningPolicyRead,
)
def read_climate_screening_policy(
    organization: Organization = Depends(
        get_authorized_organization_or_404
    ),
) -> ClimateScreeningPolicyRead:
    """Return the authenticated bank's screening age policy."""

    return ClimateScreeningPolicyRead(
        organization_id=organization.id,
        max_age_days=organization.climate_screening_max_age_days,
    )


@router.patch(
    "/climate-screening-policy",
    response_model=ClimateScreeningPolicyRead,
)
def update_climate_screening_policy(
    payload: ClimateScreeningPolicyUpdate,
    organization: Organization = Depends(
        get_authorized_organization_or_404
    ),
    user: User = Depends(
        require_roles(UserRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> ClimateScreeningPolicyRead:
    """Update only the authenticated bank's screening age policy."""

    previous_value = organization.climate_screening_max_age_days
    new_value = payload.max_age_days

    organization.climate_screening_max_age_days = new_value

    record_audit_event(
        db,
        organization_id=organization.id,
        actor_user_id=user.id,
        action="organization.climate_screening_policy_updated",
        entity_type="organization",
        entity_id=organization.id,
        before_data={
            "max_age_days": previous_value,
        },
        after_data={
            "max_age_days": new_value,
        },
    )

    db.commit()
    db.refresh(organization)

    return ClimateScreeningPolicyRead(
        organization_id=organization.id,
        max_age_days=organization.climate_screening_max_age_days,
    )
