
"""CSV and Excel parsing and validation for collateral imports.

This module validates uploaded data only. It never writes to the database.
"""

import csv
import io
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from ccr.schemas.collateral import CollateralCreate
from ccr.schemas.collateral_import import (
    CollateralImportPreview,
    CollateralImportRowPreview,
    ImportIssue,
)
from ccr.schemas.text import without_hidden_characters
from ccr.services.coordinate_plausibility import find_coordinate_warning
from ccr.services.spreadsheet_reader import (
    SpreadsheetError,
    convert_xlsx_to_csv,
)


MAX_CSV_BYTES = 10 * 1024 * 1024
MAX_CSV_ROWS = 10_000

REQUIRED_HEADERS = {
    "external_ref",
    "property_type",
    "is_synthetic",
}

ALLOWED_HEADERS = {
    "external_ref",
    "owner_reference",
    "property_type",
    "description",
    "country_code",
    "region",
    "city",
    "latitude",
    "longitude",
    "is_synthetic",
}


class CSVImportError(ValueError):
    """Raised when the uploaded CSV file cannot be processed."""


@dataclass
class CSVValidationResult:
    """Preview plus validated payloads for a later import operation."""

    preview: CollateralImportPreview
    valid_records: list[dict[str, Any]]


def _add_issue(
    issues: list[ImportIssue],
    row_number: int,
    code: str,
    message: str,
    field: str | None = None,
) -> None:
    issues.append(
        ImportIssue(
            row_number=row_number,
            field=field,
            code=code,
            message=message,
            severity="error",
        )
    )


def _add_warning(
    issues: list[ImportIssue],
    row_number: int,
    code: str,
    message: str,
    field: str | None = None,
) -> None:
    issues.append(
        ImportIssue(
            row_number=row_number,
            field=field,
            code=code,
            message=message,
            severity="warning",
        )
    )


def _normalize_row(
    row: dict[str, Any],
) -> dict[str, Any]:
    """Convert empty CSV cells to None and trim string values."""

    normalized = {}

    for key, value in row.items():
        if key is None:
            continue

        if isinstance(value, str):
            value = value.strip()
            normalized[key] = value if value else None
        else:
            normalized[key] = value

    return normalized


def validate_collateral_csv(
    content: bytes,
    *,
    first_row: int = 2,
    max_bytes: int | None = MAX_CSV_BYTES,
) -> CSVValidationResult:
    """Parse and validate CSV bytes without persisting any records.

    first_row: the number of the first data row in the uploaded file.
    """

    if not isinstance(content, bytes):
        raise TypeError("CSV content must be bytes.")

    if not content:
        raise CSVImportError("The uploaded CSV file is empty.")

    if max_bytes is not None and len(content) > max_bytes:
        raise CSVImportError("The CSV file exceeds the 10 MB limit.")

    try:
        decoded = without_hidden_characters(content.decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise CSVImportError(
            "The CSV file must use UTF-8 encoding."
        ) from exc

    try:
        reader = csv.DictReader(
            io.StringIO(decoded, newline=""),
            strict=True,
        )

        headers = reader.fieldnames

        if not headers:
            raise CSVImportError("The CSV file has no header row.")

        normalized_headers = [
            header.strip() if header else ""
            for header in headers
        ]

        if any(not header for header in normalized_headers):
            raise CSVImportError(
                "The CSV header contains an empty column name."
            )

        if len(normalized_headers) != len(set(normalized_headers)):
            raise CSVImportError(
                "The CSV file contains duplicate column names."
            )

        missing_headers = REQUIRED_HEADERS - set(normalized_headers)

        if missing_headers:
            missing = ", ".join(sorted(missing_headers))
            raise CSVImportError(
                f"Missing required CSV columns: {missing}."
            )

        unsupported_headers = (
            set(normalized_headers) - ALLOWED_HEADERS
        )

        if unsupported_headers:
            unsupported = ", ".join(sorted(unsupported_headers))
            raise CSVImportError(
                f"Unsupported CSV columns: {unsupported}."
            )

        reader.fieldnames = normalized_headers

        preview_rows = []
        valid_records = []
        total_rows = 0

        for row_number, raw_row in enumerate(reader, start=first_row):
            if row_number - first_row >= MAX_CSV_ROWS:
                raise CSVImportError(
                    "The CSV file exceeds the 10,000 row limit."
                )

            if raw_row is None:
                continue

            if None in raw_row:
                raw_external_ref = raw_row.get("external_ref")

                if isinstance(raw_external_ref, str):
                    raw_external_ref = raw_external_ref.strip() or None

                issues = []
                _add_issue(
                    issues,
                    row_number,
                    "EXTRA_VALUES",
                    "This row contains more values than the header.",
                )

                total_rows += 1
                preview_rows.append(
                    CollateralImportRowPreview(
                        row_number=row_number,
                        external_ref=raw_external_ref,
                        is_valid=False,
                        issues=issues,
                    )
                )
                continue

            normalized = _normalize_row(raw_row)

            if not any(value is not None for value in normalized.values()):
                continue

            total_rows += 1
            row_issues = []

            external_ref = normalized.get("external_ref")

            validated_data = None

            try:
                validated = CollateralCreate.model_validate(normalized)
                validated_data = validated.model_dump()
            except ValidationError as exc:
                for error in exc.errors():
                    field_path = error.get("loc", ())
                    field = (
                        str(field_path[0])
                        if field_path
                        else None
                    )
                    _add_issue(
                        row_issues,
                        row_number,
                        "INVALID_FIELD",
                        # Pydantic's reason never repeats the submitted value.
                        (
                            "The supplied value is invalid or missing: "
                            f"{error['msg']}"
                        )[:500],
                        field,
                    )

            # Missing coordinates do not invalidate the collateral record,
            # but they prevent location-based climate screening.
            if (
                validated_data is not None
                and validated_data.get("latitude") is None
                and validated_data.get("longitude") is None
            ):
                _add_warning(
                    row_issues,
                    row_number,
                    "MISSING_COORDINATES",
                    (
                        "Coordinates are missing. This collateral can be "
                        "imported, but climate location screening cannot "
                        "be performed until coordinates are supplied."
                    ),
                    "latitude",
                )

            if validated_data is not None:
                coordinate_warning = find_coordinate_warning(
                    validated_data["country_code"],
                    validated_data["latitude"],
                    validated_data["longitude"],
                )
                if coordinate_warning is not None:
                    _add_warning(
                        row_issues,
                        row_number,
                        *coordinate_warning,
                        "latitude",
                    )

            is_valid = not any(
                issue.severity == "error"
                for issue in row_issues
            ) and validated_data is not None

            preview_rows.append(
                CollateralImportRowPreview(
                    row_number=row_number,
                    external_ref=external_ref,
                    is_valid=is_valid,
                    issues=row_issues,
                )
            )

            if is_valid:
                valid_records.append(validated_data)

        # Count references across all nonblank data rows, including rows
        # rejected earlier because they contain extra CSV values.
        # Every row sharing a duplicated reference must be rejected.
        ref_counts = {}

        for row in preview_rows:
            if row.external_ref:
                ref_counts[row.external_ref] = (
                    ref_counts.get(row.external_ref, 0) + 1
                )

        duplicate_refs = {
            ref
            for ref, count in ref_counts.items()
            if count > 1
        }

        for row in preview_rows:
            if row.external_ref in duplicate_refs:
                if not any(
                    issue.code == "DUPLICATE_EXTERNAL_REF"
                    for issue in row.issues
                ):
                    _add_issue(
                        row.issues,
                        row.row_number,
                        "DUPLICATE_EXTERNAL_REF",
                        "This external reference appears more than once in the file.",
                        "external_ref",
                    )

                row.is_valid = False

        # Remove every duplicated reference from importable records.
        valid_records = [
            record
            for record in valid_records
            if record.get("external_ref") not in duplicate_refs
        ]

        # Rebuild the issue list after duplicate validation.
        all_issues = [
            issue
            for row in preview_rows
            for issue in row.issues
        ]

        valid_count = sum(
            1 for row in preview_rows if row.is_valid
        )

        invalid_count = total_rows - valid_count

        preview = CollateralImportPreview(
            total_rows=total_rows,
            valid_rows=valid_count,
            invalid_rows=invalid_count,
            rows=preview_rows,
            issues=all_issues,
        )

        return CSVValidationResult(
            preview=preview,
            valid_records=valid_records,
        )

    except csv.Error as exc:
        raise CSVImportError(
            "The CSV file has invalid formatting."
        ) from exc


def validate_collateral_upload(
    filename: str,
    content: bytes,
) -> CSVValidationResult:
    """Validate a CSV or Excel upload with one shared set of rules."""

    if filename.lower().endswith(".xlsx"):
        if len(content) > MAX_CSV_BYTES:
            raise CSVImportError("The Excel file exceeds the 10 MB limit.")
        try:
            content = convert_xlsx_to_csv(content, max_rows=MAX_CSV_ROWS)
        except SpreadsheetError as exc:
            raise CSVImportError(str(exc)) from exc

    return validate_collateral_csv(content)


def flag_existing_references(
    preview: CollateralImportPreview,
    existing_refs: set[str],
) -> CollateralImportPreview:
    """Mark preview rows whose reference is already in the register."""

    issues = []
    for row in preview.rows:
        if row.is_valid and row.external_ref in existing_refs:
            _add_issue(
                row.issues,
                row.row_number,
                "EXTERNAL_REF_ALREADY_EXISTS",
                "This external reference already exists in this organization.",
                "external_ref",
            )
            row.is_valid = False
        issues.extend(row.issues)

    valid_rows = sum(1 for row in preview.rows if row.is_valid)
    return CollateralImportPreview(
        total_rows=preview.total_rows,
        valid_rows=valid_rows,
        invalid_rows=preview.total_rows - valid_rows,
        rows=preview.rows,
        issues=issues,
    )
