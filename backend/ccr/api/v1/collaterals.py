
"""Role-protected routes for organization collaterals and valuations."""

import uuid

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
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ccr.ai.dependencies import get_optional_ai_provider
from ccr.ai.providers.base import AIProvider
from ccr.api.auth_deps import EDITOR_ROLES, require_demo_data, require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import (
    Collateral,
    LoanCollateral,
    Organization,
    User,
    UserRole,
    Valuation,
)
from ccr.schemas.collateral import (
    CollateralCreate,
    CollateralRead,
    CollateralUpdate,
)
from ccr.schemas.collateral_import import (
    CollateralImportAnalysis,
    CollateralImportPreview,
    CollateralImportReport,
    ImportMapping,
)
from ccr.schemas.valuation import ValuationCreate, ValuationRead
from ccr.services.ai_budget import CountedAIProvider
from ccr.services.audit import record_audit_event
from ccr.services.concurrency import StaleRecordError, ensure_not_stale
from ccr.services.collateral_column_mapping import (
    read_table,
    validate_mapped_table,
)
from ccr.services.collateral_import import (
    CSVImportError,
    CSVValidationResult,
    flag_existing_references,
    validate_collateral_upload,
)
from ccr.services.collateral_import_analysis import analyze_import
from ccr.services.collateral_import_execution import (
    CollateralImportConflict,
    execute_collateral_import,
    find_existing_references,
)

router = APIRouter(
    prefix="/organizations/{organization_id}/collaterals",
    tags=["collaterals"],
)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


async def _read_import_upload(file: UploadFile) -> tuple[str, bytes]:
    """Read a CSV or Excel upload with a strict size limit."""

    filename = file.filename

    if not isinstance(filename, str) or not filename.strip():
        raise HTTPException(
            status_code=422,
            detail="A CSV or Excel filename is required.",
        )

    if not filename.lower().endswith((".csv", ".xlsx")):
        raise HTTPException(
            status_code=422,
            detail="Only CSV and Excel (.xlsx) files are supported.",
        )

    content = await file.read(MAX_UPLOAD_BYTES + 1)

    if not isinstance(content, bytes):
        raise HTTPException(
            status_code=422,
            detail="Invalid uploaded file content.",
        )

    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=422,
            detail="File too large. Maximum size is 10 MB.",
        )

    if not content:
        raise HTTPException(
            status_code=422,
            detail="The uploaded file is empty.",
        )

    return filename.strip(), content


def _flag_existing(
    db: Session, organization_id: uuid.UUID, result: CSVValidationResult
) -> CollateralImportPreview:
    references = [record["external_ref"] for record in result.valid_records]
    return flag_existing_references(
        result.preview,
        find_existing_references(db, organization_id, references),
    )


@router.post(
    "/import/preview",
    response_model=CollateralImportPreview,
    status_code=200,
)
async def preview_collateral_import(
    file: UploadFile = File(...),
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    """Validate a collateral file without writing to the database."""

    try:
        filename, content = await _read_import_upload(file)
        result = await run_in_threadpool(
            validate_collateral_upload, filename, content
        )
        return await run_in_threadpool(_flag_existing, db, org.id, result)

    except CSVImportError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    finally:
        await file.close()


def _read_mapping(
    mapping: str | None = Form(default=None, max_length=50_000),
) -> ImportMapping | None:
    if mapping is None:
        return None
    try:
        return ImportMapping.model_validate_json(mapping)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail="The column mapping is invalid.",
        ) from exc


@router.post(
    "/import/analyze",
    response_model=CollateralImportAnalysis,
    status_code=200,
)
async def analyze_collateral_import(
    file: UploadFile = File(...),
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    mapping: ImportMapping | None = Depends(_read_mapping),
    sheet: int | None = Form(default=None, ge=0, lt=50),
    provider: AIProvider | None = Depends(get_optional_ai_provider),
):
    """Understand a bank file with any column names. Saves no collateral."""

    try:
        filename, content = await _read_import_upload(file)
        if mapping is not None:
            sheet = mapping.sheet
        table = await run_in_threadpool(read_table, filename, content, sheet)
        if provider is not None:
            provider = CountedAIProvider(
                provider, db, org.id, user.id, "import_columns"
            )
        analysis = await analyze_import(table, provider, mapping)
    except CSVImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        await file.close()

    preview = None
    if analysis.validation is not None:
        preview = await run_in_threadpool(
            _flag_existing, db, org.id, analysis.validation
        )

    if analysis.ai_calls:
        record_audit_event(
            db,
            organization_id=org.id,
            actor_user_id=user.id,
            action="collateral.import_columns_ai_matched",
            entity_type="collateral_import",
            entity_id=uuid.uuid4(),
            after_data={
                "calls": [
                    {
                        "provider": call.provider,
                        "model": call.model,
                        "input_tokens": call.input_tokens,
                        "output_tokens": call.output_tokens,
                    }
                    for call in analysis.ai_calls
                ],
            },
        )
        db.commit()

    return CollateralImportAnalysis(
        mapping=analysis.mapping,
        sheets=list(table.sheet_names),
        columns=analysis.columns,
        missing=analysis.missing,
        preview=preview,
        ai=analysis.ai,
    )


@router.post(
    "/import",
    response_model=CollateralImportReport,
    status_code=200,
)
async def execute_collateral_csv_import(
    file: UploadFile = File(...),
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
    mapping: ImportMapping | None = Depends(_read_mapping),
):
    """Validate and import collateral records for the caller's bank.

    Without a mapping, the file must follow the CCR template.
    """

    try:
        filename, content = await _read_import_upload(file)
        column_names = None
        if mapping is None:
            validation_result = await run_in_threadpool(
                validate_collateral_upload, filename, content
            )
        else:
            table = await run_in_threadpool(
                read_table, filename, content, mapping.sheet
            )
            validation_result = await run_in_threadpool(
                validate_mapped_table, table, mapping
            )
            header = table.header(mapping.header_row)
            column_names = {
                column.field: header[column.index][:200]
                for column in mapping.columns
            }

        require_demo_data(
            user,
            *(r["is_synthetic"] for r in validation_result.valid_records),
        )
        report = await run_in_threadpool(
            execute_collateral_import,
            db=db,
            organization_id=org.id,
            validation_result=validation_result,
            actor_user_id=user.id,
            column_names=column_names,
        )

        return report

    except CSVImportError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except CollateralImportConflict as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    finally:
        await file.close()


def _get_collateral_or_404(
    db: Session,
    organization_id: uuid.UUID,
    collateral_id: uuid.UUID,
    *,
    include_archived: bool = False,
    lock: bool = False,
):
    stmt = select(Collateral).where(
        Collateral.id == collateral_id,
        Collateral.organization_id == organization_id,
    )

    if lock:
        # Serialize edits, archiving, allocation and screening of one record.
        stmt = stmt.with_for_update().execution_options(
            populate_existing=True
        )

    if not include_archived:
        stmt = stmt.where(
            Collateral.is_archived.is_(False)
        )

    collateral = db.scalars(stmt).first()

    if collateral is None:
        raise HTTPException(
            status_code=404,
            detail="Collateral not found.",
        )

    return collateral


def _is_linked_to_loan(db: Session, collateral: Collateral) -> bool:
    return (
        db.scalar(
            select(LoanCollateral.id)
            .where(
                LoanCollateral.organization_id == collateral.organization_id,
                LoanCollateral.collateral_id == collateral.id,
            )
            .limit(1)
        )
        is not None
    )


@router.post(
    "",
    response_model=CollateralRead,
    status_code=201,
)
def create_collateral(
    payload: CollateralCreate,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    """Create a collateral and audit it in the same transaction."""

    require_demo_data(user, payload.is_synthetic)

    collateral = Collateral(
        organization_id=org.id,
        **payload.model_dump(),
    )

    db.add(collateral)

    try:
        db.flush()

        record_audit_event(
            db,
            organization_id=org.id,
            actor_user_id=user.id,
            action="collateral.created",
            entity_type="collateral",
            entity_id=collateral.id,
            after_data={
                "external_ref": collateral.external_ref,
                "owner_reference": collateral.owner_reference,
                "property_type": collateral.property_type,
                "country_code": collateral.country_code,
                "region": collateral.region,
                "city": collateral.city,
                "storm_surge_zone": collateral.storm_surge_zone,
                "rainfall_flood_zone": collateral.rainfall_flood_zone,
                "is_synthetic": collateral.is_synthetic,
            },
        )

        db.commit()

    except IntegrityError as exc:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail=(
                "A collateral with this external_ref already exists "
                "in this organization."
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise

    db.refresh(collateral)

    return collateral


@router.get(
    "",
    response_model=list[CollateralRead],
)
def list_collaterals(
    response: Response,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    include_archived: bool = Query(False),
    q: str | None = Query(None, max_length=100),
):
    """List collateral. X-Total-Count holds the unpaged number of matches."""

    stmt = select(Collateral).where(
        Collateral.organization_id == org.id
    )

    if not include_archived:
        stmt = stmt.where(
            Collateral.is_archived.is_(False)
        )

    search = (q or "").strip()
    if search:
        stmt = stmt.where(
            or_(
                *(
                    column.icontains(search, autoescape=True)
                    for column in (
                        Collateral.external_ref,
                        Collateral.owner_reference,
                        Collateral.property_type,
                        Collateral.region,
                        Collateral.city,
                    )
                )
            )
        )

    response.headers["X-Total-Count"] = str(
        db.scalar(select(func.count()).select_from(stmt.subquery()))
    )

    stmt = (
        stmt.order_by(Collateral.external_ref)
        .limit(limit)
        .offset(offset)
    )

    return db.scalars(stmt).all()


@router.get(
    "/{collateral_id}",
    response_model=CollateralRead,
)
def read_collateral(
    collateral_id: uuid.UUID,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    include_archived: bool = Query(False),
):
    return _get_collateral_or_404(
        db,
        org.id,
        collateral_id,
        include_archived=include_archived,
    )


@router.patch(
    "/{collateral_id}",
    response_model=CollateralRead,
)
def update_collateral(
    collateral_id: uuid.UUID,
    payload: CollateralUpdate,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    """Partially update a collateral record and audit the changes."""

    collateral = _get_collateral_or_404(
        db,
        org.id,
        collateral_id,
        lock=True,
    )
    require_demo_data(
        user,
        collateral.is_synthetic,
        payload.is_synthetic is not False,
    )

    try:
        ensure_not_stale(collateral, payload.expected_updated_at)
    except StaleRecordError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    updates = payload.model_dump(
        exclude_unset=True,
        exclude={"expected_updated_at"},
    )

    if not updates:
        raise HTTPException(
            status_code=422,
            detail="At least one field must be provided.",
        )

    new_latitude = updates.get(
        "latitude",
        collateral.latitude,
    )

    new_longitude = updates.get(
        "longitude",
        collateral.longitude,
    )

    if (new_latitude is None) != (new_longitude is None):
        raise HTTPException(
            status_code=422,
            detail=(
                "latitude and longitude must be provided together."
            ),
        )

    if (
        "is_synthetic" in updates
        and updates["is_synthetic"] != collateral.is_synthetic
        and _is_linked_to_loan(db, collateral)
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                "The synthetic flag cannot change while this collateral "
                "is linked to a loan."
            ),
        )

    audit_fields = (
        "external_ref",
        "owner_reference",
        "property_type",
        "country_code",
        "region",
        "city",
        "latitude",
        "longitude",
        "storm_surge_zone",
        "rainfall_flood_zone",
        "is_synthetic",
    )

    before_data = {
        field: getattr(collateral, field)
        for field in audit_fields
    }

    for field, value in updates.items():
        setattr(collateral, field, value)

    after_data = {
        field: getattr(collateral, field)
        for field in audit_fields
    }

    try:
        record_audit_event(
            db,
            organization_id=org.id,
            actor_user_id=user.id,
            action="collateral.updated",
            entity_type="collateral",
            entity_id=collateral.id,
            before_data=before_data,
            after_data=after_data,
        )

        db.commit()

    except IntegrityError as exc:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail=(
                "The update conflicts with an existing collateral "
                "record in this organization."
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise

    db.refresh(collateral)

    return collateral


@router.delete(
    "/{collateral_id}",
    response_model=CollateralRead,
)
def archive_collateral(
    collateral_id: uuid.UUID,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(UserRole.ADMIN, UserRole.PLATFORM_ADMIN)
    ),
):
    """Archive and audit without permanently deleting financial records."""

    collateral = _get_collateral_or_404(
        db,
        org.id,
        collateral_id,
        lock=True,
    )
    require_demo_data(user, collateral.is_synthetic)

    if _is_linked_to_loan(db, collateral):
        raise HTTPException(
            status_code=409,
            detail=(
                "This collateral secures at least one loan. Release its "
                "loan allocations before archiving it."
            ),
        )

    before_data = {
        "is_archived": False,
    }

    collateral.is_archived = True

    after_data = {
        "is_archived": True,
    }

    try:
        record_audit_event(
            db,
            organization_id=org.id,
            actor_user_id=user.id,
            action="collateral.archived",
            entity_type="collateral",
            entity_id=collateral.id,
            before_data=before_data,
            after_data=after_data,
        )

        db.commit()

    except IntegrityError as exc:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Unable to archive this collateral.",
        ) from exc

    except Exception:
        db.rollback()
        raise

    db.refresh(collateral)

    return collateral


@router.post(
    "/{collateral_id}/restore",
    response_model=CollateralRead,
)
def restore_collateral(
    collateral_id: uuid.UUID,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(UserRole.ADMIN, UserRole.PLATFORM_ADMIN)
    ),
):
    """Restore an archived collateral and audit the restoration."""

    collateral = _get_collateral_or_404(
        db,
        org.id,
        collateral_id,
        include_archived=True,
        lock=True,
    )
    require_demo_data(user, collateral.is_synthetic)

    if not collateral.is_archived:
        raise HTTPException(
            status_code=409,
            detail="Collateral is not archived.",
        )

    before_data = {
        "is_archived": True,
    }

    collateral.is_archived = False

    after_data = {
        "is_archived": False,
    }

    try:
        record_audit_event(
            db,
            organization_id=org.id,
            actor_user_id=user.id,
            action="collateral.restored",
            entity_type="collateral",
            entity_id=collateral.id,
            before_data=before_data,
            after_data=after_data,
        )

        db.commit()

    except IntegrityError as exc:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Unable to restore this collateral.",
        ) from exc

    except Exception:
        db.rollback()
        raise

    db.refresh(collateral)

    return collateral


@router.post(
    "/{collateral_id}/valuations",
    response_model=ValuationRead,
    status_code=201,
)
def create_valuation(
    collateral_id: uuid.UUID,
    payload: ValuationCreate,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    """Create a valuation and record its audit event atomically."""

    collateral = _get_collateral_or_404(
        db,
        org.id,
        collateral_id,
    )
    require_demo_data(user, collateral.is_synthetic, payload.is_synthetic)

    valuation = Valuation(
        collateral_id=collateral.id,
        **payload.model_dump(),
    )

    db.add(valuation)

    try:
        db.flush()

        record_audit_event(
            db,
            organization_id=org.id,
            actor_user_id=user.id,
            action="valuation.created",
            entity_type="valuation",
            entity_id=valuation.id,
            after_data={
                "collateral_id": str(collateral.id),
                "value_amount": str(valuation.value_amount),
                "currency": valuation.currency,
                "valuation_date": str(valuation.valuation_date),
                "source": valuation.source,
                "is_synthetic": valuation.is_synthetic,
            },
        )

        db.commit()

    except IntegrityError as exc:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Unable to create this valuation.",
        ) from exc

    except Exception:
        db.rollback()
        raise

    db.refresh(valuation)

    return valuation


@router.get(
    "/{collateral_id}/valuations",
    response_model=list[ValuationRead],
)
def list_valuations(
    collateral_id: uuid.UUID,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    include_archived: bool = Query(False),
):
    collateral = _get_collateral_or_404(
        db,
        org.id,
        collateral_id,
        include_archived=include_archived,
    )

    stmt = (
        select(Valuation)
        .where(
            Valuation.collateral_id == collateral.id
        )
        .order_by(
            Valuation.valuation_date.desc(),
            Valuation.id,
        )
        .limit(limit)
        .offset(offset)
    )

    return db.scalars(stmt).all()
