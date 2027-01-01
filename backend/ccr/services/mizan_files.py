"""Read the two files of a Mizan test: the collateral and the bank's rates.

Nothing is guessed. A row that is incomplete or unclear is left out with its
reasons. One problem in the rates file rejects that file, because every result
depends on it.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from ccr.services.administrative_division import (
    AdministrativeDivisionResolutionError,
)
from ccr.services.collateral_column_mapping import (
    _ARABIC_NUMBERS,
    _COLUMN_NAMES,
    HEADER_SEARCH_ROWS,
    MAX_COLUMNS,
    ImportTable,
    _is_other_kind,
    _number,
    read_table,
)
from ccr.services.collateral_import import CSVImportError
from ccr.services.mizan_engine import CASES, FILS, HUNDRED, PropertyInput
from ccr.services.spreadsheet_reader import SpreadsheetError, read_sheet_starts
from ccr.services.uae_emirate_resolver import UAEEmirateResolver
from ccr.services.uae_places import simplify, stated_emirate

HAZARDS = ("storm_surge", "rainfall_flood")
ZONES = range(1, 6)
OLD_VALUATION = timedelta(days=365)
MAX_AMOUNT = Decimal("1e15")
# A larger difference than this is not explained by a rounded ratio.
LTV_TOLERANCE = Decimal("1")


class MizanFileError(ValueError):
    """The file cannot be used. The message says why."""


PORTFOLIO_COLUMNS: dict[str, tuple[str, ...]] = {
    "reference": (*_COLUMN_NAMES["external_ref"], "reference", "المرجع"),
    "property_type": _COLUMN_NAMES["property_type"],
    "collateral_kind": _COLUMN_NAMES["collateral_kind"],
    "emirate": ("emirate", "region", "الإمارة"),
    "latitude": _COLUMN_NAMES["latitude"],
    "longitude": _COLUMN_NAMES["longitude"],
    "value": (
        "property value", "value", "market value", "property value aed",
        "market value aed", "value aed", "valuation", "valuation amount",
        "collateral value", "collateral value aed", "appraised value",
        "قيمة العقار", "القيمة السوقية", "القيمة", "قيمة الضمان", "قيمة التقييم",
    ),
    "value_date": (
        "valuation date", "value date", "date of valuation", "appraisal date",
        "تاريخ التقييم",
    ),
    "currency": ("currency", "currency code", "العملة"),
    "loan_amount": (
        "loan amount", "loan amount aed", "loan balance", "loan balance aed",
        "outstanding balance", "outstanding balance aed", "outstanding amount",
        "exposure amount", "exposure amount aed", "exposure value aed",
        "exposure", "exposure aed",
        "مبلغ القرض", "رصيد القرض", "الرصيد القائم", "مبلغ التمويل",
    ),
    "loan_reference": (
        "loan reference", "loan ref", "loan id", "loan no", "loan number",
        "facility id", "facility number", "facility reference",
        "رقم القرض", "مرجع القرض", "رقم التمويل",
    ),
    "ltv": (
        "loan to value", "loan to value ratio", "ltv", "ltv ratio", "ltv pct",
        "نسبة القرض إلى القيمة",
    ),
    "storm_surge": (
        "storm surge zone", "storm zone", "surge zone", "coastal flood zone",
        "منطقة العاصفة البحرية", "منطقة فيضان البحر",
    ),
    "rainfall_flood": (
        "rainfall flood zone", "rain flood zone", "rainfall zone", "rain zone",
        "منطقة فيضان الأمطار", "منطقة فيضان المطر",
    ),
}

RATE_COLUMNS: dict[str, tuple[str, ...]] = {
    "hazard": ("hazard", "الخطر"),
    "zone": ("zone", "flood zone", "zone number", "المنطقة", "رقم المنطقة"),
    "property_type": ("property type", "نوع العقار"),
    "central": (
        "shock pct", "shock", "shock percent", "value loss pct",
        "valuation shock", "valuation shock pct",
        "نسبة الانخفاض", "نسبة انخفاض القيمة",
    ),
    "low": ("low pct", "shock low pct", "low", "أقل نسبة"),
    "high": ("high pct", "shock high pct", "high", "أعلى نسبة"),
}

# The property types that the Central Bank's 2025 report names.
_TYPES = {
    "villa": (
        "villa", "villas", "residential villa", "townhouse",
        "فيلا", "فلة", "فيلا سكنية",
    ),
    "apartment": (
        "apartment", "apartments", "flat", "residential apartment",
        "residential tower", "شقة", "شقة سكنية",
    ),
    "hotel": ("hotel", "hotels", "فندق"),
    "under_construction": (
        "under construction", "under construction property", "تحت الإنشاء",
        "قيد الإنشاء",
    ),
    "commercial": (
        "commercial", "commercial building", "commercial buildings", "office",
        "offices", "office building", "office complex", "retail", "shop",
        "retail mall", "shopping mall", "تجاري", "عقار تجاري", "مكتب",
        "مكاتب", "محل", "محل تجاري",
    ),
    "warehouse": ("warehouse", "warehouses", "مستودع", "مخزن"),
    "leisure": (
        "leisure", "entertainment", "entertainment leisure",
        "entertainment and leisure", "ترفيهي",
    ),
}
_TYPE_BY_NAME = {simplify(n): key for key, ns in _TYPES.items() for n in ns}

_HAZARD_BY_NAME = {
    simplify(name): key
    for key, names in {
        "storm_surge": (
            "storm surge", "coastal flood", "العاصفة البحرية", "فيضان البحر",
        ),
        "rainfall_flood": (
            "rainfall flood", "rain flood", "rainfall", "فيضان الأمطار",
            "فيضان المطر",
        ),
    }.items()
    for name in names
}


def type_key(name: str) -> str:
    """The same key for a type in both files, whatever a bank calls it."""

    name = simplify(name)
    return _TYPE_BY_NAME.get(name, name)


def decimal_of(text: str) -> Decimal | None:
    """Read 1,250,000.50 or ١٢٥٠٠٠٠٫٥. Anything unclear is None."""

    text = text.translate(_ARABIC_NUMBERS).replace("٬", ",").strip()
    if not re.fullmatch(r"(\d{1,3}(,\d{3})+|\d+)(\.\d+)?", text):
        return None
    return Decimal(text.replace(",", ""))


def _zone(text: str) -> int | None:
    # Not simplify(): it would drop the sign of -3.
    text = text.translate(_ARABIC_NUMBERS).strip().lower()
    match = re.fullmatch(r"(?:zone|منطقة|المنطقة)?\s*([1-5])(?:\.0+)?", text)
    return int(match[1]) if match else None


def _rate(text: str) -> Decimal | None:
    number = decimal_of(text.removesuffix("%"))
    # Excel stores 23.4 as 23.400000000000002.
    return None if number is None else number.quantize(Decimal("1e-6")).normalize()


def _date(text: str) -> tuple[date | None, bool]:
    """Return the date, and whether day and month could be exchanged."""

    text = text.translate(_ARABIC_NUMBERS).strip()
    try:
        if match := re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T]|$)", text):
            return date(*map(int, match.groups())), False
        if match := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", text):
            day, month, year = map(int, match.groups())
            return date(year, month, day), day <= 12 and day != month
    except ValueError:
        pass
    return None, False


# ---------- Tables ----------


def _find_header(rows: list[list[str]], names: dict) -> tuple[int, int]:
    """Return (score, index) of the row that names the most columns."""

    known = {simplify(n): key for key, group in names.items() for n in group}
    scores = [
        (len({known.get(simplify(cell)) for cell in row} - {None}), -index)
        for index, row in enumerate(rows[:HEADER_SEARCH_ROWS])
    ]
    score, index = max(scores, default=(0, 0))
    return score, -index


def _open(
    filename: str, content: bytes, names: dict, label: str
) -> tuple[ImportTable, int, dict[str, int]]:
    """Return the table, its header index and the column of each field."""

    try:
        sheet = None
        if filename.lower().endswith(".xlsx"):
            starts = read_sheet_starts(
                content, rows=HEADER_SEARCH_ROWS, max_columns=MAX_COLUMNS
            )
            scores = [_find_header(rows, names)[0] for _, rows in starts]
            sheet = scores.index(max(scores)) if scores else 0
        table = read_table(filename, content, sheet)
    except (CSVImportError, SpreadsheetError) as exc:
        raise MizanFileError(str(exc)) from exc

    _, header = _find_header(table.rows, names)
    known = {simplify(n): key for key, group in names.items() for n in group}
    columns: dict[str, int] = {}
    for index, cell in enumerate(table.rows[header]):
        key = known.get(simplify(cell))
        if key in columns and key != "collateral_kind":
            # Choosing one of them would be a guess.
            raise MizanFileError(
                f"The {label} file has more than one column for the same "
                "detail. Keep one of them."
            )
        if key:
            columns[key] = index
    return table, header, columns


def _records(table: ImportTable, header: int, columns: dict[str, int]):
    for index in range(header + 1, len(table.rows)):
        row = table.rows[index]
        if any(cell.strip() for cell in row):
            yield index + 1, {
                key: row[column].strip() if column < len(row) else ""
                for key, column in columns.items()
            }


# ---------- Rates ----------


@dataclass
class RateTable:
    # (hazard, zone, type) -> percent for each case.
    rates: dict[tuple[str, int, str], dict[str, Decimal]]
    warnings: list[str] = field(default_factory=list)

    def rows(self) -> list[dict]:
        return [
            {
                "hazard": hazard, "zone": zone, "property_type": kind,
                **{case: rate.get(case) for case in CASES},
            }
            for (hazard, zone, kind), rate in sorted(self.rates.items())
        ]


def read_rates(filename: str, content: bytes) -> RateTable:
    table, header, columns = _open(filename, content, RATE_COLUMNS, "rates")
    if not {"hazard", "zone", "property_type", "central"} <= set(columns):
        raise MizanFileError(
            "The rates file needs these columns: hazard, zone, property_type "
            "and shock_pct."
        )
    if ("low" in columns) != ("high" in columns):
        raise MizanFileError(
            "The rates file needs both low_pct and high_pct, or neither."
        )

    rates: dict[tuple[str, int, str], dict[str, Decimal]] = {}
    # Rates between 0 and 1 that are written without a percent sign.
    unclear_rows = []
    for row, cells in _records(table, header, columns):
        hazard = _HAZARD_BY_NAME.get(simplify(cells["hazard"]))
        zone = _zone(cells["zone"])
        kind = type_key(cells["property_type"])
        values = {
            case: _rate(cells[case]) for case in CASES if cells.get(case)
        }
        if (
            not hazard or not zone or not kind or "central" not in values
            or ("low" in values) != ("high" in values)
            or any(v is None or v > HUNDRED for v in values.values())
        ):
            raise MizanFileError(
                f"Row {row} of the rates file is incomplete or not valid."
            )
        if values.get("low", 0) > values["central"] or values[
            "central"
        ] > values.get("high", HUNDRED):
            raise MizanFileError(
                f"Row {row} of the rates file: the low, central and high rates "
                "are not in order."
            )
        if (hazard, zone, kind) in rates:
            raise MizanFileError(
                f"Row {row} of the rates file repeats an earlier rate."
            )
        rates[hazard, zone, kind] = values
        if 0 < values["central"] <= 1 and not cells["central"].endswith("%"):
            unclear_rows.append((row, values["central"]))

    if not rates:
        raise MizanFileError("The rates file has no rates.")
    highest = max(rate["central"] for rate in rates.values())
    if unclear_rows and highest <= 1:
        # A cell that Excel shows as 33% is stored as 0.33.
        raise MizanFileError(
            "All rates are 1 or less. Write 33 for thirty-three percent, "
            "not 0.33 or a percentage cell."
        )
    for row, rate in unclear_rows:
        # The same cell among rates like 33. It would count as 0.33 percent.
        if rate < 1:
            raise MizanFileError(
                f"Row {row} of the rates file has a rate between 0 and 1, and "
                "other rates are higher. Write 33 for thirty-three percent, or "
                "0.5% for half a percent."
            )

    warnings = []
    if any(
        rates[h, z, k]["central"] < rates[h, lower, k]["central"]
        for h, z, k in rates for lower in ZONES
        if lower < z and (h, lower, k) in rates
    ):
        warnings.append("RATES_FALL_WITH_ZONE")
    return RateTable(rates, warnings)


# ---------- Collateral ----------


@dataclass
class PortfolioRow:
    row_number: int
    reference: str
    property_type: str
    emirate: str | None
    loan_reference: str | None
    zone: int | None = None
    value: Decimal | None = None
    value_is_derived: bool = False
    value_date: date | None = None
    # The full balance, as the file states it.
    loan_balance: Decimal | None = None
    shocks: dict[str, Decimal] | None = None
    # Why it is left out. Empty when it is calculated.
    reasons: list[str] = field(default_factory=list)
    # What a person should check. Never changes a number.
    warnings: list[str] = field(default_factory=list)

    def as_input(self) -> PropertyInput:
        # The prefix keeps a loan apart from a property with the same name.
        key = (
            f"loan:{self.loan_reference}" if self.loan_reference
            else f"row:{self.row_number}"
        )
        return PropertyInput(
            self.row_number, key, self.loan_balance, self.value, self.shocks
        )


def _amount(text: str) -> Decimal | None:
    amount = decimal_of(text)
    if amount is None or amount >= MAX_AMOUNT:
        return None
    return amount.quantize(FILS, rounding=ROUND_HALF_UP)


def _ratio_reader(texts: list[str]):
    """Banks write 0.79, 79 or 79%. The whole column tells which it is."""

    plain = [
        n for t in texts if not t.endswith("%") and (n := decimal_of(t))
    ]
    if not plain or max(plain) <= 3:
        scale = Decimal(1)
    elif min(plain) > 3:
        scale = HUNDRED
    else:
        scale = None

    def read(text: str) -> Decimal | None:
        if text.endswith("%"):
            number = decimal_of(text[:-1])
            return number / HUNDRED if number else None
        number = decimal_of(text)
        return number / scale if number and scale else None

    return read


def _location_warning(cells: dict[str, str], emirate: str | None) -> str | None:
    if not cells.get("latitude") or not cells.get("longitude"):
        return None
    latitude, longitude = _number(cells["latitude"]), _number(cells["longitude"])
    if latitude is None or longitude is None:
        return "LOCATION_NOT_VALID"
    try:
        found = UAEEmirateResolver().resolve(
            latitude=latitude, longitude=longitude
        )
    except AdministrativeDivisionResolutionError:
        return "LOCATION_OUTSIDE_UAE"
    if emirate and stated_emirate(found.name, "AE") != emirate:
        return "LOCATION_IN_OTHER_EMIRATE"
    return None


def read_portfolio(
    filename: str, content: bytes, *, rates: RateTable, hazard: str, today: date
) -> list[PortfolioRow]:
    table, header, columns = _open(
        filename, content, PORTFOLIO_COLUMNS, "collateral"
    )
    if "property_type" not in columns and "collateral_kind" in columns:
        columns["property_type"] = columns["collateral_kind"]
    for key, message in (
        ("reference", "The collateral file has no property reference column."),
        ("property_type", "The collateral file has no property type column."),
        ("loan_amount", "The collateral file has no loan amount column."),
        ("currency", "The collateral file has no currency column."),
    ):
        if key not in columns:
            raise MizanFileError(message)
    if not {"value", "ltv"} & set(columns):
        raise MizanFileError(
            "The collateral file has no property value column, and no "
            "loan-to-value column to work it out from."
        )
    if hazard not in columns:
        raise MizanFileError(
            "The collateral file has no flood zone column for this hazard. "
            "Add the zone number of each property, from 1 to 5."
        )

    records = list(_records(table, header, columns))
    if not records:
        raise MizanFileError("The collateral file has no rows.")
    references = Counter(cells["reference"] for _, cells in records)
    loan_rows = Counter(
        cells["loan_reference"] for _, cells in records
        if cells.get("loan_reference")
    )
    read_ratio = _ratio_reader([c["ltv"] for _, c in records if c.get("ltv")])

    rows = []
    for number, cells in records:
        kind = type_key(cells["property_type"])
        emirate = stated_emirate(cells.get("emirate"), "AE")
        loan_reference = cells.get("loan_reference") or None
        row = PortfolioRow(
            number, cells["reference"], kind, emirate, loan_reference
        )
        rows.append(row)
        leave_out, warn = row.reasons.append, row.warnings.append

        if any(
            _is_other_kind(cells.get(name, ""))
            for name in ("collateral_kind", "property_type")
        ):
            leave_out("NOT_REAL_ESTATE")
            continue
        if not row.reference:
            leave_out("REFERENCE_MISSING")
        elif references[row.reference] > 1:
            leave_out("REFERENCE_REPEATED")
        if simplify(cells["currency"]) not in ("aed", "درهم", "درهم اماراتي"):
            leave_out(
                "CURRENCY_NOT_AED" if cells["currency"] else "CURRENCY_MISSING"
            )

        row.loan_balance = _amount(cells["loan_amount"])
        if row.loan_balance is None:
            leave_out("LOAN_AMOUNT_NOT_VALID")

        ratio = read_ratio(cells["ltv"]) if cells.get("ltv") else None
        is_shared = loan_reference and loan_rows[loan_reference] > 1
        if cells.get("value"):
            row.value = _amount(cells["value"])
            if not row.value:
                row.value = None
                leave_out("VALUE_NOT_VALID")
        elif ratio and row.loan_balance and not is_shared:
            row.value = (row.loan_balance / ratio).quantize(
                FILS, rounding=ROUND_HALF_UP
            )
            row.value_is_derived = True
            warn("VALUE_DERIVED")
        else:
            leave_out("VALUE_MISSING")

        row.zone = _zone(cells[hazard])
        if row.zone is None:
            leave_out("ZONE_NOT_VALID" if cells[hazard] else "ZONE_MISSING")
        if not kind:
            leave_out("PROPERTY_TYPE_MISSING")
        elif not any(h == hazard and k == kind for h, _, k in rates.rates):
            leave_out("PROPERTY_TYPE_WITHOUT_RATE")
        elif row.zone is not None:
            row.shocks = rates.rates.get((hazard, row.zone, kind))
            if row.shocks is None:
                leave_out("NO_RATE_FOR_ZONE")

        if emirate is None:
            warn("EMIRATE_NOT_KNOWN")
        if warning := _location_warning(cells, emirate):
            warn(warning)
        if cells.get("value") and row.value is not None:
            text = cells.get("value_date", "")
            row.value_date, unclear = _date(text)
            if row.value_date is None:
                warn("VALUATION_DATE_MISSING")
            elif unclear:
                warn("VALUATION_DATE_UNCLEAR")
            elif row.value_date > today:
                warn("VALUATION_DATE_IN_FUTURE")
            elif today - row.value_date > OLD_VALUATION:
                warn("VALUATION_OLD")
            if ratio and row.loan_balance is not None and not is_shared and abs(
                row.loan_balance / row.value - ratio
            ) * HUNDRED > LTV_TOLERANCE:
                warn("LTV_DOES_NOT_MATCH")

    _check_shared_loans(rows)
    return rows


def _check_shared_loans(rows: list[PortfolioRow]) -> None:
    loans: dict[str, list[PortfolioRow]] = defaultdict(list)
    for row in rows:
        if row.loan_reference:
            loans[row.loan_reference].append(row)
    for members in loans.values():
        if len(members) < 2:
            continue
        balances = {row.loan_balance for row in members} - {None}
        if len(balances) > 1:
            for row in members:
                row.reasons.append("LOAN_BALANCES_DIFFER")
        elif any(row.reasons for row in members):
            # Without one of its properties, the loan would look uncovered.
            for row in members:
                if not row.reasons:
                    row.reasons.append("OTHER_PROPERTY_OF_LOAN_LEFT_OUT")
