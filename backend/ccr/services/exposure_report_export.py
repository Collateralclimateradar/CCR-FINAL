"""CSV and Excel files of the collateral climate exposure report."""

import csv
import io
from datetime import datetime
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from ccr.schemas.text import without_hidden_characters
from ccr.services.climate_concentration import hazard_levels_of
from ccr.services.collateral_climate_exposure import (
    CollateralClimateExposureReport,
)

# Spreadsheet programs run text that starts with one of these as a formula.
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def build_export_rows(
    report: CollateralClimateExposureReport,
) -> tuple[list[str], list[list[object]]]:
    """Return the header and one row per collateral."""

    # One amount column per currency, so that columns can be summed safely.
    currencies = sorted(report.allocated_exposure_by_currency)
    header = None
    rows = []

    for item in report.items:
        linkage = item.credit_linkage
        record = {
            "external_reference": item.external_reference,
            "property_type": item.property_type,
            "region": item.region,
            "city": item.city,
            "is_synthetic": item.is_synthetic,
            **hazard_levels_of(item),
            # The area the levels describe, and why the location needs review.
            "screened_area": "; ".join(
                sorted(
                    {
                        hazard.administrative_area
                        for hazard in item.hazards
                        if hazard.administrative_area
                    }
                )
            ),
            # A whole emirate, or a map cell of about 90 m at the coordinates.
            "coastal_covers": next(
                (
                    "point" if hazard.assessment_scope == "point" else "emirate"
                    for hazard in item.hazards
                    if hazard.hazard == "coastal"
                ),
                None,
            ),
            "location_review": item.location_review,
            "has_elevated_climate_hazard": item.has_elevated_climate_hazard,
            "screening_freshness": item.screening_freshness,
            "last_screened_at": item.last_screened_at,
            "needs_climate_screening": item.needs_climate_screening,
            "loan_references": "; ".join(
                allocation.loan_reference
                for allocation in item.loan_allocations
            ),
            **{
                f"allocated_exposure_{currency}": (
                    item.allocated_exposure_by_currency.get(currency)
                )
                for currency in currencies
            },
            "valuation_amount": linkage.valuation_amount,
            "valuation_currency": linkage.valuation_currency,
            "valuation_date": linkage.valuation_date,
            "credit_linkage_status": linkage.status,
            "exposure_to_value_pct": linkage.exposure_to_value_pct,
        }
        header = list(record)
        rows.append(list(record.values()))

    return header or ["external_reference"], rows


def csv_value(value: object) -> object:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str) and value.startswith(_FORMULA_STARTS):
        return f"'{value}"
    return value


def export_report_csv(report: CollateralClimateExposureReport) -> bytes:
    header, rows = build_export_rows(report)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(header)
    writer.writerows([csv_value(value) for value in row] for row in rows)
    # The byte order mark makes Excel read Arabic text correctly.
    return output.getvalue().encode("utf-8-sig")


def export_report_xlsx(report: CollateralClimateExposureReport) -> bytes:
    header, rows = build_export_rows(report)
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Collateral")
    sheet.freeze_panes = "B2"

    def cell(value: object) -> WriteOnlyCell:
        if isinstance(value, datetime):
            value = value.isoformat()
        value = without_hidden_characters(value)
        result = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            # Keep text as text, even when it looks like a formula.
            result.data_type = "s"
        elif isinstance(value, Decimal):
            result.number_format = "#,##0.00"
        return result

    sheet.append(header)
    for row in rows:
        sheet.append([cell(value) for value in row])

    notice = workbook.create_sheet("Notice")
    notice.append([report.assessment_notice])

    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()
