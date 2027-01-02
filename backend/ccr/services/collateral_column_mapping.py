"""Read bank files whose columns do not follow the CCR template.

Known column names are matched here, by rule. A mapping only says which column
holds which field. The values then pass the same validation as the template.
"""

import csv
import io
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from ccr.schemas.collateral_import import (
    CollateralImportPreview,
    ImportIssue,
    ImportMapping,
    MappedField,
)
from ccr.schemas.text import without_hidden_characters
from ccr.services.cell_values import ARABIC_NUMBERS
from ccr.services.collateral_import import (
    MAX_CSV_BYTES,
    MAX_CSV_ROWS,
    CSVImportError,
    CSVValidationResult,
    validate_collateral_csv,
)
from ccr.services.spreadsheet_reader import (
    RowLimitError,
    SpreadsheetError,
    convert_xlsx_to_csv,
    read_sheet_starts,
)
from ccr.services.uae_places import PLACE_BY_NAME, simplify

HEADER_SEARCH_ROWS = 20
MAX_COLUMNS = 200
# A reference column may hold a few duplicates by mistake, but not mostly.
MIN_UNIQUE_REFERENCES = 0.5
MIN_NUMERIC_COORDINATES = 0.8

_COLUMN_NAMES: dict[MappedField, tuple[str, ...]] = {
    "external_ref": (
        "external ref", "external reference", "collateral id", "collateral ref",
        "collateral reference", "collateral no", "collateral number",
        "collateral code", "property id", "property ref", "property reference",
        "property no", "property number", "property code",
        "رقم الضمان", "مرجع الضمان", "كود الضمان", "رمز الضمان",
        "رقم العقار", "مرجع العقار", "كود العقار", "رمز العقار",
        "asset id", "asset ref", "asset reference", "asset no", "asset number",
        "asset code", "رقم الأصل", "مرجع الأصل", "كود الأصل",
    ),
    "owner_reference": (
        "owner reference", "owner ref", "owner id", "owner number",
        "customer id", "customer no", "customer number", "customer reference",
        "client id", "client number", "cif", "cif no", "cif number",
        "رقم العميل", "مرجع العميل", "كود العميل", "رقم المالك", "مرجع المالك",
    ),
    "property_type": (
        "property type", "type of property", "property category",
        "asset category", "نوع العقار", "فئة العقار",
    ),
    "description": (
        "description", "property description", "collateral description",
        "الوصف", "وصف العقار", "وصف الضمان",
    ),
    "country_code": ("country code", "country", "الدولة", "رمز الدولة"),
    "region": ("region", "emirate", "الإمارة"),
    "city": ("city", "city district", "المدينة"),
    "latitude": ("latitude", "lat", "خط العرض", "دائرة العرض"),
    "longitude": ("longitude", "long", "lng", "lon", "خط الطول"),
    "coordinates": (
        "coordinates", "gps", "gps coordinates", "property coordinates",
        "latitude longitude", "lat long", "lat lng", "lat lon",
        "الإحداثيات", "إحداثيات العقار", "إحداثيات الموقع",
    ),
    "is_synthetic": ("is synthetic", "synthetic"),
    "collateral_kind": ("collateral type", "collateral class", "نوع الضمان"),
    "value_amount": (
        "property value", "value", "value amount", "market value", "property value aed",
        "market value aed", "value aed", "valuation", "valuation amount",
        "collateral value", "collateral value aed", "appraised value",
        "قيمة العقار", "القيمة السوقية", "القيمة", "قيمة الضمان", "قيمة التقييم",
    ),
    "value_date": (
        "valuation date", "value date", "date of valuation", "appraisal date",
        "تاريخ التقييم",
    ),
    "value_currency": (
        "currency", "currency code", "value currency", "valuation currency",
        "العملة",
    ),
    "storm_surge_zone": (
        "storm surge zone", "storm zone", "surge zone", "coastal flood zone",
        "منطقة العاصفة البحرية", "منطقة فيضان البحر",
    ),
    "rainfall_flood_zone": (
        "rainfall flood zone", "rain flood zone", "rainfall zone", "rain zone",
        "منطقة فيضان الأمطار", "منطقة فيضان المطر",
    ),
}

_PROPERTY_TYPES = {
    "residential": (
        "residential", "residential tower", "residential building",
        "سكني", "عقار سكني",
    ),
    "villa": ("villa", "villas", "فيلا", "فلة", "فيلا سكنية"),
    "apartment": ("apartment", "apartments", "flat", "شقة", "شقة سكنية"),
    "office": (
        "office", "offices", "office building", "office complex",
        "مكتب", "مكاتب",
    ),
    "retail": (
        "retail", "shop", "retail mall", "shopping mall",
        "محل", "محل تجاري", "تجزئة",
    ),
    "commercial": ("commercial", "commercial building", "تجاري", "عقار تجاري"),
    "warehouse": ("warehouse", "مستودع", "مخزن"),
    "industrial": (
        "industrial", "industrial facility", "manufacturing plant", "صناعي",
    ),
    "hotel": ("hotel", "فندق"),
    "land": ("land", "plot", "agricultural land", "أرض", "قطعة أرض"),
    "mixed_use": ("mixed use", "متعدد الاستخدامات", "متعدد الاستخدام"),
}
PROPERTY_TYPES = tuple(_PROPERTY_TYPES)

# Collateral that has no property to screen. Other kinds are not judged.
_NOT_REAL_ESTATE = (
    "equipment", "machinery", "vehicle", "vehicles", "inventory",
    "receivables", "cash", "deposit", "deposits", "cash deposits",
    "fixed deposit", "securities", "shares", "bonds", "gold", "guarantee",
    "personal guarantee", "corporate guarantee", "bank guarantee",
    "intellectual property",
    "معدات", "آلات", "سيارة", "سيارات", "مركبات", "مخزون", "بضائع",
    "ذمم مدينة", "نقد", "وديعة", "ودائع", "أسهم", "سندات", "ذهب", "كفالة",
    "كفالة شخصية", "ضمان شخصي", "ملكية فكرية",
)

_UAE = (
    "ae", "uae", "u a e", "are", "united arab emirates", "الإمارات",
    "الإمارات العربية المتحدة", "دولة الإمارات العربية المتحدة",
)


def _index(names: dict) -> dict[str, str]:
    return {
        simplify(name): key for key, group in names.items() for name in group
    }


_FIELD_BY_NAME = _index(_COLUMN_NAMES)
# What a property is worth and where it floods. A wrong column would change
# amounts, so a person confirms every one that is not certain.
VALUE_FIELDS = frozenset({
    "value_amount", "value_date", "value_currency", "storm_surge_zone",
    "rainfall_flood_zone",
})
_TYPE_BY_NAME = _index(_PROPERTY_TYPES)
_UAE_NAMES = {simplify(name) for name in _UAE}
_OTHER_KINDS = {simplify(name) for name in _NOT_REAL_ESTATE}


@dataclass
class ImportTable:
    """The rows of an uploaded file, exactly as they were read."""

    rows: list[list[str]]
    # A cell without a heading means a shifted row in CSV, but not in Excel.
    rejects_extra_values: bool
    sheet: int = 0
    # Only when there is a choice.
    sheet_names: tuple[str, ...] = ()

    def header(self, header_row: int) -> list[str]:
        cells = [cell.strip() for cell in self.rows[header_row - 1]]
        while cells and not cells[-1]:
            cells.pop()
        return cells

    def values(self, header_row: int, index: int) -> list[str]:
        """The filled cells of one column."""

        return [
            row[index].strip()
            for row in self.rows[header_row:]
            if index < len(row) and row[index].strip()
        ]


def _score(cells: list[str]) -> int:
    """How many different known column names a row holds.

    Sheets of loans also have currencies and dates, so those do not count.
    """

    found = {_FIELD_BY_NAME.get(simplify(cell)) for cell in cells}
    return len(found - VALUE_FIELDS - {None})


def _choose_sheet(starts: list[tuple[str, list[list[str]]]]) -> int:
    """The sheet with the most known columns, or else the first one."""

    scores = [max(map(_score, rows), default=0) for _, rows in starts]
    return scores.index(max(scores)) if scores else 0


def read_table(
    filename: str, content: bytes, sheet: int | None = None
) -> ImportTable:
    """Read a file. sheet: the worksheet a person chose, if any."""

    sheet_names: tuple[str, ...] = ()
    is_excel = filename.lower().endswith(".xlsx")

    if len(content) > MAX_CSV_BYTES:
        raise CSVImportError("The file exceeds the 10 MB limit.")
    if is_excel:
        try:
            starts = read_sheet_starts(
                content, rows=HEADER_SEARCH_ROWS, max_columns=MAX_COLUMNS
            )
            if sheet is None:
                sheet = _choose_sheet(starts)
            elif sheet >= len(starts):
                raise CSVImportError("The file does not have this sheet.")
            if len(starts) > 1:
                sheet_names = tuple(name for name, _ in starts)
            content = convert_xlsx_to_csv(
                content,
                sheet_index=sheet,
                max_rows=MAX_CSV_ROWS + HEADER_SEARCH_ROWS,
                max_columns=MAX_COLUMNS + 1,
            )
        except RowLimitError as exc:
            raise CSVImportError(
                "The file exceeds the 10,000 row limit."
            ) from exc
        except SpreadsheetError as exc:
            raise CSVImportError(str(exc)) from exc

    elif sheet:
        raise CSVImportError("The file does not have this sheet.")

    try:
        text = without_hidden_characters(content.decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise CSVImportError(
            "The CSV file must use UTF-8 encoding. "
            "Save it as Excel (.xlsx) and try again."
        ) from exc

    first_line = next((line for line in text.splitlines() if line.strip()), "")
    delimiter = "," if is_excel else max(",;\t", key=first_line.count)

    rows: list[list[str]] = []
    try:
        for row in csv.reader(
            io.StringIO(text, newline=""), delimiter=delimiter, strict=True
        ):
            if len(row) > MAX_COLUMNS:
                raise CSVImportError(
                    f"The file has more than {MAX_COLUMNS} columns."
                )
            if len(rows) >= MAX_CSV_ROWS * 10:
                raise CSVImportError("The file exceeds the 10,000 row limit.")
            rows.append(row)
    except csv.Error as exc:
        raise CSVImportError("The CSV file has invalid formatting.") from exc

    if not any(cell.strip() for row in rows for cell in row):
        raise CSVImportError("The uploaded file has no data.")

    return ImportTable(
        rows,
        rejects_extra_values=not is_excel,
        sheet=sheet or 0,
        sheet_names=sheet_names,
    )


def find_header_row(table: ImportTable) -> tuple[int, bool]:
    """Return the row number, and whether it holds any known column name."""

    first_filled = None
    best_row, best_score = 1, 0
    for number, row in enumerate(table.rows[:HEADER_SEARCH_ROWS], start=1):
        filled = [cell for cell in row if cell.strip()]
        if first_filled is None and len(filled) > 1:
            first_filled = number
        score = _score(filled)
        if score > best_score:
            best_row, best_score = number, score

    if best_score:
        return best_row, True
    return first_filled or 1, False


def match_known_columns(
    table: ImportTable, header_row: int
) -> dict[int, MappedField]:
    header = table.header(header_row)
    matched: dict[int, MappedField] = {}
    for index, name in enumerate(header):
        field = _FIELD_BY_NAME.get(simplify(name))
        if field and field not in matched.values():
            matched[index] = field

    # Banks also call the kind of property "collateral type".
    kind = next((i for i, f in matched.items() if f == "collateral_kind"), None)
    if (
        kind is not None
        and "property_type" not in matched.values()
        and not any(map(_is_other_kind, table.values(header_row, kind)))
    ):
        matched[kind] = "property_type"

    # Separate columns are more precise than a combined one.
    if {"latitude", "longitude"} <= set(matched.values()):
        matched = {i: f for i, f in matched.items() if f != "coordinates"}
    elif "coordinates" in matched.values():
        matched = {
            i: f for i, f in matched.items() if f not in ("latitude", "longitude")
        }
    return matched


def repeated_value_columns(
    header: list[str], matched: dict[int, MappedField]
) -> set[int]:
    """Columns with a second one of the same meaning in the file."""

    found = [_FIELD_BY_NAME.get(simplify(name)) for name in header]
    return {
        index for index, field in matched.items()
        if field in VALUE_FIELDS and found.count(field) > 1
    }


def _is_other_kind(value: str) -> bool:
    return simplify(value) in _OTHER_KINDS


def unknown_property_types(values: list[str]) -> list[str]:
    return sorted({v for v in values if simplify(v) not in _TYPE_BY_NAME})


def values_contradict(field: MappedField, values: list[str]) -> bool:
    """Whether the cells cannot be what the column name suggests."""

    if not values:
        return False
    if field == "external_ref":
        return len(set(values)) / len(values) <= MIN_UNIQUE_REFERENCES
    if field in ("latitude", "longitude"):
        limit = 90 if field == "latitude" else 180
        numbers = [_number(value) for value in values]
        valid = sum(n is not None and abs(n) <= limit for n in numbers)
        return valid / len(values) < MIN_NUMERIC_COORDINATES
    if field == "coordinates":
        valid = sum(_split_coordinates(value) is not None for value in values)
        return valid / len(values) < MIN_NUMERIC_COORDINATES
    return False


def missing_fields(mapping: ImportMapping) -> list[str]:
    """What a person must supply before anything can be imported."""

    mapped = {column.field for column in mapping.columns}
    missing = [f for f in ("external_ref", "property_type") if f not in mapped]
    for one, other in (("latitude", "longitude"), ("longitude", "latitude")):
        if one in mapped and other not in mapped:
            missing.append(other)
    if "is_synthetic" not in mapped and mapping.is_synthetic is None:
        missing.append("is_synthetic")
    return missing


def check_mapping(table: ImportTable, mapping: ImportMapping) -> None:
    if mapping.header_row > min(len(table.rows), HEADER_SEARCH_ROWS):
        raise CSVImportError("The column mapping does not match this file.")
    width = len(table.header(mapping.header_row))
    if any(column.index >= width for column in mapping.columns):
        raise CSVImportError("The column mapping does not match this file.")


def validate_mapped_table(
    table: ImportTable,
    mapping: ImportMapping,
    *,
    provisional: bool = False,
) -> CSVValidationResult:
    """Rewrite the rows in the template's columns and validate them.

    provisional: check the rows before a person says whether the data is real.
    The result must not be saved.
    """

    check_mapping(table, mapping)
    missing = missing_fields(mapping)
    if provisional and "is_synthetic" in missing:
        missing.remove("is_synthetic")
        mapping = mapping.model_copy(update={"is_synthetic": True})
    if missing:
        raise CSVImportError(
            f"Choose the columns for: {', '.join(missing)}."
        )

    index_of = {column.field: column.index for column in mapping.columns}
    types = mapping.property_types or {}
    names: list[str] = [
        f for f in index_of if f not in ("coordinates", "collateral_kind")
    ]
    if "coordinates" in index_of:
        names += ["latitude", "longitude"]
    if "is_synthetic" not in index_of:
        names.append("is_synthetic")
    header = table.header(mapping.header_row)
    in_dirhams = (
        "value_currency" not in index_of and "value_amount" in index_of
        and {"aed", "درهم"}
        & set(simplify(header[index_of["value_amount"]]).split())
    )
    if in_dirhams:
        names.append("value_currency")

    width = len(header)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(names)

    for row in table.rows[mapping.header_row:]:
        # A blank row keeps its place, so row numbers match the file.
        if not any(cell.strip() for cell in row):
            writer.writerow([""] * max(len(names), 2))
            continue

        record = {
            field: _convert(field, row[index].strip(), types)
            for field, index in index_of.items()
            if index < len(row)
        }
        if "coordinates" in record:
            cell = record.pop("coordinates")
            # Text that is not a pair of numbers is kept, so it is rejected.
            record["latitude"], record["longitude"] = (
                _split_coordinates(cell) or (cell, cell)
            )
        if "is_synthetic" not in index_of:
            record["is_synthetic"] = "true" if mapping.is_synthetic else "false"

        if in_dirhams:
            record["value_currency"] = "AED"

        values = [record.get(name, "") for name in names]
        if table.rejects_extra_values and any(c.strip() for c in row[width:]):
            values.append("extra")
        writer.writerow(values)

    result = validate_collateral_csv(
        output.getvalue().encode("utf-8"),
        first_row=mapping.header_row + 1,
        # Rewriting may add characters, and the upload was already limited.
        max_bytes=None,
    )
    if "collateral_kind" not in index_of:
        return result
    return _leave_out_other_kinds(table, index_of["collateral_kind"], result)


def _leave_out_other_kinds(
    table: ImportTable, index: int, result: CSVValidationResult
) -> CSVValidationResult:
    """CCR holds real estate. Say so once, instead of any other problem."""

    rows, records = [], []
    remaining = iter(result.valid_records)
    for row in result.preview.rows:
        record = next(remaining) if row.is_valid else None
        cells = table.rows[row.row_number - 1]
        if index < len(cells) and _is_other_kind(cells[index]):
            row = row.model_copy(update={
                "is_valid": False,
                "issues": [ImportIssue(
                    row_number=row.row_number,
                    code="NOT_REAL_ESTATE",
                    message="This collateral is not real estate, so it is "
                    "not imported.",
                )],
            })
        elif record is not None:
            records.append(record)
        rows.append(row)

    return CSVValidationResult(
        preview=CollateralImportPreview(
            total_rows=len(rows),
            valid_rows=len(records),
            invalid_rows=len(rows) - len(records),
            rows=rows,
            issues=[issue for row in rows for issue in row.issues],
        ),
        valid_records=records,
    )


def _convert(field: str, value: str, types: dict[str, str]) -> str:
    name = simplify(value)
    if field in ("latitude", "longitude"):
        number = _number(value)
        return value if number is None else _coordinate_text(number)
    if field == "property_type":
        return types.get(value) or _TYPE_BY_NAME.get(name) or value
    if field in ("region", "city"):
        return PLACE_BY_NAME.get(name) or value
    if field == "country_code":
        return "AE" if name in _UAE_NAMES else value.upper()
    if field == "is_synthetic":
        return {"نعم": "true", "لا": "false"}.get(name, value)
    return value


def _number(value: str) -> Decimal | None:
    """Read 25.2048, 25,2048, ٢٥٫٢٠٤٨ or 25.2048° as the same number."""

    text = value.translate(ARABIC_NUMBERS).strip().rstrip("°").strip()
    if re.fullmatch(r"-?\d{1,3},\d+", text):
        text = text.replace(",", ".")
    if not re.fullmatch(r"[+-]?\d{1,3}(\.\d*)?", text):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _coordinate_text(number: Decimal) -> str:
    # Six decimals is about 0.1 m, and is all the register stores.
    return f"{round(number, 6):f}"


def _split_coordinates(value: str) -> tuple[str, str] | None:
    parts = [p for p in re.split(r"[,;،\s]+", value.strip(" ()[]")) if p]
    if len(parts) != 2:
        return None
    numbers = [_number(part) for part in parts]
    if numbers[0] is None or numbers[1] is None:
        return None
    return _coordinate_text(numbers[0]), _coordinate_text(numbers[1])
