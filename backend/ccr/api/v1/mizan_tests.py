"""Mizan: climate stress tests of real estate collateral."""

import uuid
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
)
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ccr.ai.dependencies import get_optional_ai_provider
from ccr.ai.providers.base import AIProvider
from ccr.api.auth_deps import EDITOR_ROLES, require_demo_data, require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.api.v1.collaterals import _read_import_upload
from ccr.db.session import get_db
from ccr.models import MizanTest, Organization, User
from ccr.schemas.text import CLEANED
from ccr.services.coverage_plan import uncovered_loans
from ccr.services.mizan_demo import demo_file
from ccr.services.mizan_files import MizanFileError
from ccr.services.mizan_records import read_register
from ccr.services.mizan_tests import (
    export_test,
    is_unchanged,
    run_test,
    save_test,
)
from ccr.services.report_queue import report_turn

router = APIRouter(
    prefix="/organizations/{organization_id}/mizan-tests",
    tags=["mizan-tests"],
)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

Hazard = Literal["storm_surge", "rainfall_flood"]
TestName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120), CLEANED
]


class MizanTestRead(BaseModel):
    id: uuid.UUID
    name: str
    hazard: str
    is_synthetic: bool
    uses_demo_rates: bool
    method_version: str
    input_sha256: str
    result_sha256: str
    summary: dict
    created_at: datetime


class MizanTestDetail(MizanTestRead):
    created_by: str
    # False would mean that the stored result is not the one that was saved.
    is_unchanged: bool
    # True when Climate Guard AI can turn a written goal into the form.
    can_read_goal: bool


class UncoveredLoanRead(BaseModel):
    # None when the file has no loan reference for the property.
    loan_reference: str | None
    properties: list[str]
    property_types: list[str]
    emirates: list[str]
    loan_balance: Decimal
    value_after: Decimal
    uncovered_after: Decimal


class MizanPreview(BaseModel):
    hazard: str
    uses_demo_rates: bool
    summary: dict
    left_out: list[dict]


def _workbook(content: bytes, filename: str) -> Response:
    return Response(
        content, media_type=XLSX,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


async def _calculate(
    db: Session,
    organization_id: uuid.UUID,
    *,
    hazard: str,
    portfolio: UploadFile | None,
    from_records: bool,
    rates: UploadFile | None,
    is_synthetic: bool,
) -> dict:
    if from_records == bool(portfolio):
        raise HTTPException(
            status_code=422,
            detail="Choose the collateral file or the records in CCR.",
        )
    collateral_file = await _read_import_upload(portfolio) if portfolio else None
    rates_file = await _read_import_upload(rates) if rates else None

    def calculate() -> dict:
        if collateral_file:
            return run_test(
                hazard=hazard, portfolio=collateral_file, rates=rates_file
            )
        with report_turn(db):
            register = read_register(
                db, organization_id, hazard=hazard, is_synthetic=is_synthetic
            )
            return run_test(hazard=hazard, portfolio=register, rates=rates_file)

    try:
        return await run_in_threadpool(calculate)
    except MizanFileError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _get(db: Session, organization_id: uuid.UUID, test_id: uuid.UUID) -> MizanTest:
    test = db.scalar(
        select(MizanTest).where(
            MizanTest.id == test_id,
            MizanTest.organization_id == organization_id,
        )
    )
    if test is None:
        raise HTTPException(status_code=404, detail="Test not found.")
    return test


@router.get("/demo-files/{name}")
def download_demo_file(
    name: Literal["collateral", "rates"],
    org: Organization = Depends(get_authorized_organization_or_404),
):
    return _workbook(demo_file(name), f"mizan-demo-{name}.xlsx")


@router.post("/preview", response_model=MizanPreview)
async def preview_mizan_test(
    portfolio: UploadFile | None = File(None),
    from_records: bool = Form(False),
    rates: UploadFile | None = File(None),
    hazard: Hazard = Form(...),
    is_synthetic: bool = Form(...),
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    """Show what would be calculated and what is left out. Saves nothing."""

    require_demo_data(user, is_synthetic)
    outcome = await _calculate(
        db, org.id, hazard=hazard, portfolio=portfolio,
        from_records=from_records, rates=rates, is_synthetic=is_synthetic,
    )
    return {
        **outcome,
        "left_out": [
            {k: item[k] for k in ("row_number", "reference", "reasons")}
            for item in outcome["items"] if item["reasons"]
        ],
    }


@router.post("", response_model=MizanTestRead, status_code=201)
async def create_mizan_test(
    portfolio: UploadFile | None = File(None),
    from_records: bool = Form(False),
    rates: UploadFile | None = File(None),
    hazard: Hazard = Form(...),
    is_synthetic: bool = Form(...),
    name: TestName = Form(...),
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    require_demo_data(user, is_synthetic)
    organization_id, user_id = org.id, user.id
    outcome = await _calculate(
        db, organization_id, hazard=hazard, portfolio=portfolio,
        from_records=from_records, rates=rates, is_synthetic=is_synthetic,
    )
    try:
        return await run_in_threadpool(
            save_test, db, outcome, organization_id=organization_id,
            user_id=user_id,
            name=name, is_synthetic=is_synthetic,
        )
    except MizanFileError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("", response_model=list[MizanTestRead])
def list_mizan_tests(
    response: Response,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    mine = MizanTest.organization_id == org.id
    response.headers["X-Total-Count"] = str(
        db.scalar(select(func.count()).select_from(MizanTest).where(mine))
    )
    return db.scalars(
        select(MizanTest).where(mine)
        .order_by(MizanTest.created_at.desc(), MizanTest.id.desc())
        .limit(limit).offset(offset)
    ).all()


@router.get("/{test_id}", response_model=MizanTestDetail)
def read_mizan_test(
    test_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
):
    test = _get(db, org.id, test_id)
    return {
        **{name: getattr(test, name) for name in MizanTestRead.model_fields},
        "created_by": db.scalar(
            select(User.full_name).where(User.id == test.created_by_user_id)
        ),
        "is_unchanged": is_unchanged(test),
        "can_read_goal": provider is not None,
    }


@router.get("/{test_id}/items")
def read_mizan_test_items(
    test_id: uuid.UUID,
    response: Response,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    view: Literal["calculated", "warnings", "left_out"] = "calculated",
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> list[dict]:
    """The properties, those with the largest uncovered amount first."""

    items = _get(db, org.id, test_id).items
    if view == "left_out":
        found = [item for item in items if not item["result"]]
    else:
        found = [
            item for item in items
            if item["result"] and (view != "warnings" or item["warnings"])
        ]
        found.sort(key=lambda item: (
            -Decimal(item["result"]["uncovered_after"]),
            -Decimal(item["result"]["loss"]), item["row_number"],
        ))
    response.headers["X-Total-Count"] = str(len(found))
    return found[offset : offset + limit]


@router.get(
    "/{test_id}/uncovered-loans", response_model=list[UncoveredLoanRead]
)
def read_uncovered_loans(
    test_id: uuid.UUID,
    response: Response,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """One line for each loan, the largest uncovered amount first."""

    loans = uncovered_loans(_get(db, org.id, test_id))
    response.headers["X-Total-Count"] = str(len(loans))
    return [
        {**asdict(loan), "uncovered_after": loan.amount}
        for loan in loans[offset : offset + limit]
    ]


@router.get("/{test_id}/export")
def export_mizan_test(
    test_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
):
    test = _get(db, org.id, test_id)
    return _workbook(export_test(test), f"mizan-{test.created_at:%Y-%m-%d}-{str(test.id)[:8]}.xlsx")
