
"""Read-only API for collateral climate and loan exposure reporting."""

import uuid
from dataclasses import replace
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from ccr.api.auth_deps import get_current_user
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import Organization, User
from ccr.schemas.collateral_climate_exposure import (
    CollateralClimateExposureRead,
    CollateralClimateExposureReportRead,
    ConcentrationReportRead,
)
from ccr.services.audit import record_audit_event
from ccr.services.climate_concentration import (
    GroupBy,
    summarize_concentration,
)
from ccr.services.climate_screening_policy import (
    get_climate_screening_max_age_days,
)
from ccr.services.collateral_climate_exposure import (
    CollateralClimateExposureReport,
    get_collateral_climate_exposure_report,
)
from ccr.services.exposure_report_export import (
    export_report_csv,
    export_report_xlsx,
)
from ccr.services.report_queue import report_turn


router = APIRouter(
    prefix="/organizations/{organization_id}/collateral-climate-exposure",
    tags=["collateral-climate-exposure"],
)


def report_as_json(report: CollateralClimateExposureReport) -> bytes:
    """Write one collateral at a time.

    Checking the whole report at once needs several times more memory.
    """

    items = b",".join(
        CollateralClimateExposureRead.model_validate(item)
        .model_dump_json().encode()
        for item in report.items
    )
    frame = CollateralClimateExposureReportRead.model_validate(
        replace(report, items=())
    ).model_dump_json().encode()
    return frame.replace(b'"items":[]', b'"items":[' + items + b"]", 1)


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

    with report_turn(db):
        report = get_collateral_climate_exposure_report(
            db,
            organization_id=org.id,
            max_age_days=get_climate_screening_max_age_days(org),
        )
        return Response(report_as_json(report), media_type="application/json")


@router.get("/concentration", response_model=ConcentrationReportRead)
def read_climate_concentration(
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    group_by: GroupBy = Query("region"),
):
    """Show where collateral, loan exposure and hazards are concentrated."""

    with report_turn(db):
        report = get_collateral_climate_exposure_report(
            db,
            organization_id=org.id,
            max_age_days=get_climate_screening_max_age_days(org),
        )
        return {
            "group_by": group_by,
            "collateral_count": report.collateral_count,
            "allocated_exposure_by_currency": (
                report.allocated_exposure_by_currency
            ),
            "groups": summarize_concentration(report, group_by),
            "assessment_notice": report.assessment_notice,
        }


@router.get("/export", response_class=Response)
def export_collateral_climate_exposure_report(
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    file_format: Literal["csv", "xlsx"] = Query("xlsx", alias="format"),
):
    """Download the exposure report. Every download is audited."""

    with report_turn(db):
        report = get_collateral_climate_exposure_report(
            db,
            organization_id=org.id,
            max_age_days=get_climate_screening_max_age_days(org),
        )

        if file_format == "csv":
            content = export_report_csv(report)
            media_type = "text/csv; charset=utf-8"
        else:
            content = export_report_xlsx(report)
            media_type = (
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            )

    record_audit_event(
        db,
        organization_id=org.id,
        actor_user_id=user.id,
        action="exposure_report.exported",
        entity_type="exposure_report",
        entity_id=org.id,
        after_data={
            "format": file_format,
            "collateral_count": report.collateral_count,
        },
    )
    db.commit()

    day = datetime.now(timezone.utc).date().isoformat()
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                "attachment; filename="
                f'"ccr-climate-exposure-{day}.{file_format}"'
            ),
            "Cache-Control": "no-store",
        },
    )


# Declared last, so that the fixed paths above are matched first.
@router.get("/{collateral_id}", response_model=CollateralClimateExposureRead)
def read_single_collateral_climate_exposure(
    collateral_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
):
    """Return the report entry of one active collateral."""

    report = get_collateral_climate_exposure_report(
        db,
        organization_id=org.id,
        max_age_days=get_climate_screening_max_age_days(org),
        collateral_id=collateral_id,
    )
    if not report.items:
        raise HTTPException(status_code=404, detail="Collateral not found.")
    return report.items[0]
