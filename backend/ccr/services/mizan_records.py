"""Read the collateral and loans that are recorded in CCR for a Mizan test.

They become the same cells as a row of an uploaded file, and pass the same
rules, so that both ways give the same result.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.models import Collateral, Loan, LoanCollateral, Valuation
from ccr.services.loan_register import ENDED_LOAN_STATUSES
from ccr.services.mizan_files import (
    MizanFileError,
    PortfolioRow,
    RateTable,
    judge,
)

# More would need more memory than a small server has.
MAX_RECORDS = 20_000


@dataclass
class Register:
    # In the order of their references, like the rows of a file.
    records: list[tuple[int, dict[str, str]]]
    # The open loans of each property, by its number.
    loans: dict[int, list[str]]
    # Loans with a property that is archived, so that one is missing here.
    incomplete: set[str] = field(default_factory=set)
    # Loans with a part of the balance that no property secures.
    partly_linked: set[str] = field(default_factory=set)

    def content(self) -> list:
        """Everything that the result depends on, for its fingerprint."""

        return [
            [[number, cells] for number, cells in self.records],
            [[number, names] for number, names in self.loans.items()],
            sorted(self.incomplete), sorted(self.partly_linked),
        ]


def read_register(
    db: Session, organization_id: uuid.UUID, *, hazard: str, is_synthetic: bool
) -> Register:
    zone = getattr(Collateral, f"{hazard}_zone")
    mine = (
        Collateral.organization_id == organization_id,
        Collateral.is_synthetic.is_(is_synthetic),
        Collateral.is_archived.is_(False),
    )
    # Loans first: a property that is added meanwhile has no loan yet.
    links = db.execute(
        select(
            LoanCollateral.collateral_id,
            LoanCollateral.allocated_exposure_amount,
            Loan.external_ref, Loan.outstanding_balance, Loan.currency,
        )
        .join(Loan, Loan.id == LoanCollateral.loan_id)
        .where(
            LoanCollateral.organization_id == organization_id,
            Loan.is_synthetic.is_(is_synthetic),
            Loan.status.not_in(ENDED_LOAN_STATUSES),
        )
        .order_by(Loan.external_ref)
    ).all()
    # The last one in this order is the newest.
    newest: dict[uuid.UUID, tuple] = {}
    for item, amount, currency, day in db.execute(
        select(
            Valuation.collateral_id, Valuation.value_amount,
            Valuation.currency, Valuation.valuation_date,
        )
        .join(Collateral, Collateral.id == Valuation.collateral_id)
        .where(*mine)
        .order_by(Valuation.valuation_date, Valuation.created_at, Valuation.id)
    ):
        newest[item] = (amount, currency, day)
    properties = db.execute(
        select(
            Collateral.id, Collateral.external_ref, Collateral.property_type,
            Collateral.region, Collateral.latitude, Collateral.longitude,
            zone.label("zone"),
        )
        .where(*mine).order_by(Collateral.external_ref)
        .limit(MAX_RECORDS + 1)
    ).all()
    if not properties:
        raise MizanFileError("There is no recorded collateral of this kind.")
    if len(properties) > MAX_RECORDS:
        raise MizanFileError(
            f"A test can hold {MAX_RECORDS:,} properties. Use files for a part of them."
        )

    loans_of = defaultdict(list)
    members, allocated, balances = defaultdict(set), defaultdict(Decimal), {}
    for link in links:
        loans_of[link.collateral_id].append(link)
        members[link.external_ref].add(link.collateral_id)
        allocated[link.external_ref] += link.allocated_exposure_amount
        balances[link.external_ref] = link.outstanding_balance

    known = {item.id for item in properties}
    register = Register(
        records=[], loans={},
        incomplete={name for name, ids in members.items() if ids - known},
        partly_linked={
            name for name, amount in allocated.items() if amount < balances[name]
        },
    )
    for number, item in enumerate(properties, start=1):
        value, value_currency, day = newest.get(item.id, (None, None, None))
        loans = loans_of[item.id]
        one = loans[0] if len(loans) == 1 else None
        currencies = {value_currency, *(loan.currency for loan in loans)}
        other = sorted(currencies - {None, "AED"})
        register.loans[number] = [loan.external_ref for loan in loans]
        register.records.append((number, {
            "reference": item.external_ref,
            "property_type": item.property_type,
            "emirate": item.region or "",
            "latitude": _text(item.latitude),
            "longitude": _text(item.longitude),
            "value": _text(value),
            "value_date": day.isoformat() if day else "",
            "currency": other[0] if other else "AED",
            # Without exactly one loan it is left out below.
            "loan_amount": _text(one.outstanding_balance if one else Decimal(0)),
            "loan_reference": one.external_ref if one else "",
            hazard: _text(item.zone),
        }))
    return register


def _text(value: Decimal | int | None) -> str:
    return "" if value is None else format(Decimal(value), "f")


def rows_of(
    register: Register, *, rates: RateTable, hazard: str, today: date
) -> list[PortfolioRow]:
    rows = judge(register.records, rates=rates, hazard=hazard, today=today)
    secured = defaultdict(list)
    for row in rows:
        loans = register.loans[row.row_number]
        for name in loans:
            secured[name].append(row)
        if not loans:
            row.reasons.append("LOAN_NOT_LINKED")
            row.loan_balance = None
        elif len(loans) > 1:
            # Each loan alone would count the whole value of the property.
            row.reasons.append("PROPERTY_OF_SEVERAL_LOANS")
            row.loan_balance = None
        elif loans[0] in register.partly_linked:
            row.warnings.append("LOAN_PARTLY_LINKED")
    for name, members in secured.items():
        if name in register.incomplete or any(row.reasons for row in members):
            for row in members:
                if not row.reasons:
                    row.reasons.append("OTHER_PROPERTY_OF_LOAN_LEFT_OUT")
    return rows
