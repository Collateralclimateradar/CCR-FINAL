"""Read a bank's loan file, check every row, and save the loans in one step.

Nothing is guessed. A row that is unclear is left out with its reason, and a
loan that is already recorded is never changed.
"""

import re
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ccr.models import Collateral, Loan, LoanCollateral
from ccr.schemas.collateral_import import ImportIssue
from ccr.schemas.loan import LoanCreate
from ccr.services.audit import record_audit_event
from ccr.services.collateral_column_mapping import _ARABIC_NUMBERS, _COLUMN_NAMES
from ccr.services.loan_register import ENDED_LOAN_STATUSES, LoanConflictError
from ccr.services.mizan_files import (
    PORTFOLIO_COLUMNS,
    MizanFileError as LoanFileError,
    _amount,
    _date,
    _open,
    _records,
)
from ccr.services.uae_places import simplify

LOAN_COLUMNS: dict[str, tuple[str, ...]] = {
    "external_ref": (
        "external ref", "external reference", "loan code", "loan account number",
        "facility ref", "facility no", "كود القرض", "رمز القرض",
        *PORTFOLIO_COLUMNS["loan_reference"],
    ),
    "borrower_reference": (
        "borrower reference", "borrower ref", "borrower id", "borrower number",
        "customer id", "customer no", "customer number", "customer reference",
        "client id", "client number", "cif", "cif no", "cif number",
        "مرجع المقترض", "رقم المقترض", "كود المقترض",
        "رقم العميل", "مرجع العميل", "كود العميل",
    ),
    "original_amount": (
        "original amount", "original amount aed", "original loan amount",
        "loan amount", "loan amount aed", "principal", "principal amount",
        "approved amount", "sanctioned amount", "disbursed amount",
        "المبلغ الأصلي", "أصل القرض", "مبلغ القرض", "مبلغ التمويل",
    ),
    "outstanding_balance": (
        "outstanding balance", "outstanding balance aed", "outstanding amount",
        "outstanding amount aed", "outstanding", "loan balance",
        "loan balance aed", "current balance", "balance", "exposure",
        "exposure amount", "exposure amount aed",
        "الرصيد القائم", "رصيد القرض", "الرصيد", "الرصيد الحالي",
    ),
    "currency": PORTFOLIO_COLUMNS["currency"],
    "origination_date": (
        "origination date", "loan date", "start date", "disbursement date",
        "booking date", "value date",
        "تاريخ المنح", "تاريخ القرض", "تاريخ البداية", "تاريخ الصرف",
    ),
    "maturity_date": (
        "maturity date", "maturity", "end date", "expiry date",
        "تاريخ الاستحقاق", "تاريخ النهاية", "تاريخ الانتهاء",
    ),
    "status": ("status", "loan status", "الحالة", "حالة القرض"),
    "collateral_ref": tuple(
        name for name in _COLUMN_NAMES["external_ref"]
        if not name.startswith("external")
    ),
}
REQUIRED = (
    "external_ref", "original_amount", "outstanding_balance", "currency",
    "origination_date",
)

_STATUS_BY_NAME = {
    simplify(name): status
    for status, names in {
        "active": (
            "active", "performing", "current", "open", "نشط", "قائم", "ساري",
        ),
        "defaulted": (
            "defaulted", "default", "in default", "non performing", "npl",
            "متعثر",
        ),
        "closed": ("closed", "مغلق"),
        "paid_off": ("paid off", "fully paid", "settled", "مسدد", "مسدد بالكامل"),
    }.items()
    for name in names
}

MESSAGES = {
    "INVALID_FIELD": "The value is missing or not valid.",
    "EXTRA_VALUES": "The row has more values than the file has columns.",
    "DUPLICATE_LOAN": (
        "The loan reference is repeated in the file. Keep one row for each loan."
    ),
    "LOAN_ALREADY_EXISTS": (
        "This loan is already recorded. The file does not change it."
    ),
    "BALANCE_ABOVE_ORIGINAL": (
        "The outstanding balance is higher than the original amount."
    ),
    "MATURITY_BEFORE_ORIGINATION": (
        "The maturity date is before the origination date."
    ),
    "STATUS_NOT_KNOWN": "Write active, defaulted, closed or paid off.",
    "PAID_OFF_WITH_BALANCE": "A paid-off loan must have a zero balance.",
    "DATE_UNCLEAR": "The date was read with the day first. Check it.",
    "COLLATERAL_NOT_FOUND": (
        "No active collateral has this reference. Import the collateral first."
    ),
    "COLLATERAL_DEMO_DIFFERS": (
        "A demo record cannot be linked to a real record."
    ),
    "LOAN_NOT_LINKED": (
        "The loan has ended or has no balance, so it is saved without a link "
        "to its collateral."
    ),
}
WARNINGS = {"DATE_UNCLEAR", "LOAN_NOT_LINKED"}


@dataclass
class LoanFile:
    header: list[str]
    # Which column of the file holds each detail.
    columns: dict[str, int]
    rows: list[tuple[int, dict[str, str]]]
    # Rows that are shifted, because a value holds a comma for example.
    shifted: set[int]

    @property
    def missing(self) -> list[str]:
        return [name for name in REQUIRED if name not in self.columns]


@dataclass
class LoanCheck:
    total_rows: int
    loans: list[dict[str, Any]] = field(default_factory=list)
    # (place in loans, the collateral that secures it)
    links: list[tuple[int, uuid.UUID]] = field(default_factory=list)
    issues: list[ImportIssue] = field(default_factory=list)

    def totals(self) -> list[dict[str, Any]]:
        found = defaultdict(list)
        for loan in self.loans:
            found[loan["currency"]].append(loan["outstanding_balance"])
        return [
            {
                "currency": currency, "loans": len(balances),
                "outstanding_balance": f"{sum(balances):.2f}",
            }
            for currency, balances in sorted(found.items())
        ]


def read_loan_file(
    filename: str, content: bytes, chosen: dict[str, int] | None = None
) -> LoanFile:
    """chosen: the columns that a person picked, in place of the known names."""

    table, header_index, columns = _open(filename, content, LOAN_COLUMNS, "loan")
    header = table.header(header_index + 1)
    if chosen is not None:
        if any(index >= len(header) for index in chosen.values()):
            raise LoanFileError("The column choice does not fit this file.")
        columns = chosen
    rows = list(_records(table, header_index, columns))
    if not rows:
        raise LoanFileError("The loan file has no rows.")
    shifted = {
        number for number, _ in rows
        if table.rejects_extra_values
        and any(cell.strip() for cell in table.rows[number - 1][len(header):])
    }
    return LoanFile(header, columns, rows, shifted)


def _refuse_month_first(file: LoanFile) -> None:
    """12/25/2024 shows that 03/04/2024 in the same file is 4 March."""

    for _, cells in file.rows:
        for name in ("origination_date", "maturity_date"):
            text = cells.get(name, "").translate(_ARABIC_NUMBERS)
            match = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-]\d{4}", text)
            if match and int(match[1]) <= 12 < int(match[2]):
                raise LoanFileError(
                    "The dates in this file have the month first. Write them "
                    "as year-month-day, for example 2024-12-25."
                )


def check_loans(
    db: Session,
    *,
    organization_id: uuid.UUID,
    file: LoanFile,
    is_synthetic: bool,
    lock: bool = False,
) -> LoanCheck:
    """Return the loans that can be saved and why the others cannot."""

    if file.missing:
        raise LoanFileError("Choose the columns that are missing.")
    _refuse_month_first(file)

    repeated = Counter(cells["external_ref"] for _, cells in file.rows)
    recorded = set(db.scalars(select(Loan.external_ref).where(
        Loan.organization_id == organization_id,
        Loan.external_ref.in_(list(repeated)),
    )))
    wanted = {cells.get("collateral_ref") for _, cells in file.rows} - {None, ""}
    properties = {}
    if wanted:
        query = select(
            Collateral.external_ref, Collateral.id, Collateral.is_synthetic
        ).where(
            Collateral.organization_id == organization_id,
            Collateral.external_ref.in_(list(wanted)),
            Collateral.is_archived.is_(False),
        ).order_by(Collateral.id)
        if lock:
            # Nobody may archive a property while loans are linked to it. The
            # fixed order keeps two imports from waiting for each other.
            query = query.with_for_update()
        properties = {row.external_ref: row for row in db.execute(query)}

    check = LoanCheck(len(file.rows))
    for number, cells in file.rows:
        found: list[tuple[str | None, str]] = []
        loan, secured_by = _read_row(cells, found, is_synthetic, properties)
        if number in file.shifted:
            found = [(None, "EXTRA_VALUES")]
        elif repeated[cells["external_ref"]] > 1 and cells["external_ref"]:
            # Choosing one of them would be a guess.
            found = [("external_ref", "DUPLICATE_LOAN")]
        elif cells["external_ref"] in recorded:
            found = [("external_ref", "LOAN_ALREADY_EXISTS")]
        check.issues += [
            ImportIssue(
                row_number=number, field=name, code=code, message=MESSAGES[code],
                severity="warning" if code in WARNINGS else "error",
            )
            for name, code in found
        ]
        if all(code in WARNINGS for _, code in found):
            if secured_by:
                check.links.append((len(check.loans), secured_by))
            check.loans.append(loan)
    return check


def _read_row(
    cells: dict[str, str],
    found: list[tuple[str | None, str]],
    is_synthetic: bool,
    properties: dict[str, Any],
) -> tuple[dict[str, Any] | None, uuid.UUID | None]:
    """Add every problem to found. Return the loan and its property."""

    original = _amount(cells["original_amount"])
    balance = _amount(cells["outstanding_balance"])
    dates = {}
    for name in ("origination_date", "maturity_date"):
        text = cells.get(name, "")
        dates[name], unclear = _date(text)
        if dates[name] is None and (text or name in REQUIRED):
            found.append((name, "INVALID_FIELD"))
        elif unclear:
            found.append((name, "DATE_UNCLEAR"))

    currency = simplify(cells["currency"])
    if currency in ("درهم", "درهم اماراتي"):
        currency = "aed"
    status = "active"
    if cells.get("status"):
        status = _STATUS_BY_NAME.get(simplify(cells["status"]))
        if status is None:
            found.append(("status", "STATUS_NOT_KNOWN"))

    if original is not None and balance is not None and balance > original > 0:
        found.append(("outstanding_balance", "BALANCE_ABOVE_ORIGINAL"))
    elif status == "paid_off" and balance:
        found.append(("outstanding_balance", "PAID_OFF_WITH_BALANCE"))
    start, end = dates["origination_date"], dates["maturity_date"]
    if start and end and end < start:
        found.append(("maturity_date", "MATURITY_BEFORE_ORIGINATION"))

    values = {
        "external_ref": cells["external_ref"],
        "borrower_reference": cells.get("borrower_reference") or None,
        "original_amount": original,
        "outstanding_balance": balance,
        "currency": currency.upper(),
        **dates,
        "status": status,
        "is_synthetic": is_synthetic,
    }
    loan = None
    try:
        # The same rules as for a loan that is added by hand.
        loan = LoanCreate(**values).model_dump()
    except ValidationError as exc:
        named = {name for name, _ in found}
        for error in exc.errors():
            name = error["loc"][0] if error["loc"] else None
            # Without a name it is a rule between two fields, named above.
            if name and name not in named:
                found.append((name, "INVALID_FIELD"))
        if all(code in WARNINGS for _, code in found):
            found.append((None, "INVALID_FIELD"))

    reference = cells.get("collateral_ref")
    if not reference:
        return loan, None
    item = properties.get(reference)
    if item is None:
        found.append(("collateral_ref", "COLLATERAL_NOT_FOUND"))
    elif item.is_synthetic != is_synthetic:
        found.append(("collateral_ref", "COLLATERAL_DEMO_DIFFERS"))
    elif loan and (status in ENDED_LOAN_STATUSES or not balance):
        found.append(("collateral_ref", "LOAN_NOT_LINKED"))
    else:
        return loan, item.id
    return loan, None


def save_loans(
    db: Session,
    *,
    organization_id: uuid.UUID,
    file: LoanFile,
    is_synthetic: bool,
    actor_user_id: uuid.UUID,
) -> LoanCheck:
    """Save every loan that passed the check, or none of them."""

    try:
        check = check_loans(
            db, organization_id=organization_id, file=file,
            is_synthetic=is_synthetic, lock=True,
        )
        loans = [
            Loan(id=uuid.uuid4(), organization_id=organization_id, **values)
            for values in check.loans
        ]
        links = [
            LoanCollateral(
                organization_id=organization_id, loan_id=loans[place].id,
                collateral_id=collateral_id,
                allocated_exposure_amount=loans[place].outstanding_balance,
            )
            for place, collateral_id in check.links
        ]
        # One order for everybody, so that two imports cannot block each other.
        db.add_all(sorted(loans, key=lambda loan: loan.external_ref))
        db.flush()
        db.add_all(links)
        db.flush()
        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="loan.imported",
            entity_type="loan_import",
            entity_id=uuid.uuid4(),
            after_data={
                "total_rows": check.total_rows,
                "imported_rows": len(loans),
                "skipped_rows": check.total_rows - len(loans),
                "linked_rows": len(links),
                "totals": check.totals(),
                "columns": {
                    name: file.header[index][:200]
                    for name, index in file.columns.items()
                },
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise LoanConflictError(
            "The import conflicts with existing database records. "
            "No records were imported."
        ) from exc
    except Exception:
        db.rollback()
        raise
    return check
