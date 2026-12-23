
"""Read-only API for collateral climate and loan exposure reporting."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ccr.api.auth_deps import get_current_user
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import Organization, User
from ccr.schemas.collateral_climate_exposure import (
    CollateralClimateExposureReportRead,
)
from ccr.services.climate_screening_policy import (
    get_climate_screening_max_age_days,
)
from ccr.services.collateral_climate_exposure import (
    get_collateral_climate_exposure_report,
)


router = APIRouter(
    prefix="/organizations/{organization_id}/collateral-climate-exposure",
    tags=["collateral-climate-exposure"],
)


@router.get(
    "",
    response_model=CollateralClimateExposureReportRead,
)
def read_collateral_climate_exposure_report(
    organization_id: uuid.UUID,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return the authenticated organization's collateral exposure report.

    This endpoint is read-only:
    - It does not call external climate providers.
    - It does not create or update climate screenings.
    - It does not modify loans or collateral allocations.
    - Organization authorization is enforced before reporting.
    """

    return get_collateral_climate_exposure_report(
        db,
        organization_id=org.id,
        max_age_days=get_climate_screening_max_age_days(org),
    )
