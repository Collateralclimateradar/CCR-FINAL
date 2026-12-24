"""Find what a bank's staff should do today, from its own records.

Rules find and count the tasks. A model may explain them (see
ccr/ai/services/daily_brief.py), but it never adds, removes or counts one.
"""

import hashlib
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ccr.models import DailyBrief, HiddenBriefTask, MizanTest, Organization
from ccr.services.audit import record_audit_event
from ccr.services.climate_screening_policy import (
    get_climate_screening_max_age_days,
)
from ccr.services.collateral_climate_exposure import (
    CollateralClimateExposure,
    get_collateral_climate_exposure_report,
)
from ccr.services.loan_collateral_integrity import (
    check_loan_collateral_integrity,
)
from ccr.services.mizan_tests import uae_today

# In the order in which they are shown.
TASKS = {
    "loans_not_covered": "urgent",
    "loan_above_value": "urgent",
    "record_errors": "urgent",
    "location_review": "soon",
    "screening_needed": "soon",
    "location_missing": "soon",
    "valuation_needed": "soon",
    "loans_without_collateral": "routine",
    "stress_test_due": "routine",
}
# Not a task, but worth telling when it changes.
ELEVATED = "elevated_hazard"

HIDE_DAYS = {"done": 1, "later": 7}
VALUATION_MAX_AGE = timedelta(days=365)
STRESS_TEST_MAX_AGE = timedelta(days=365)
MAX_EXAMPLES = 3


class BriefTaskNotFoundError(LookupError):
    """The task is not in today's brief."""


@dataclass
class BriefTask:
    code: str
    priority: str
    count: int
    # The first records, for people. Links are made from id.
    examples: list[dict]
    # Extra facts, for example an amount. Decimals.
    details: dict = field(default_factory=dict)
    is_demo: bool = False
    keys: list[str] = field(default_factory=list)


@dataclass
class Brief:
    brief_date: date
    collateral_count: int
    tasks: list[BriefTask]
    hidden: list[dict]
    # None when there is no earlier brief to compare with.
    changes: dict | None
    record: DailyBrief


def _key(value) -> str:
    return hashlib.sha256(str(value).encode()).hexdigest()[:12]


def _collateral(item: CollateralClimateExposure) -> dict:
    return {
        "id": str(item.collateral_id),
        "reference": item.external_reference,
        "property_type": item.property_type,
        "emirate": item.region,
        "elevated_hazards": [h.hazard for h in item.hazards if h.is_elevated],
    }


def _collateral_order(item: CollateralClimateExposure):
    """High hazards first, then the largest loan amount."""

    return (
        not item.has_elevated_climate_hazard,
        -max(item.allocated_exposure_by_currency.values(), default=Decimal(0)),
        item.external_reference,
    )


def _latest_test(db: Session, organization_id: uuid.UUID) -> MizanTest | None:
    """The newest test on real data, or else the newest demo."""

    return db.scalar(
        select(MizanTest)
        .where(MizanTest.organization_id == organization_id)
        .order_by(MizanTest.is_synthetic, MizanTest.created_at.desc())
        .limit(1)
    )


def _uncovered_loans(test: MizanTest) -> list[dict]:
    """Loans that the test leaves uncovered, the largest amount first."""

    loans: dict[str, dict] = {}
    amounts: dict[str, Decimal] = defaultdict(Decimal)
    for item in test.items:
        if not item["result"]:
            continue
        name = item["loan_reference"]
        key = f"loan:{name}" if name else f"row:{item['row_number']}"
        amounts[key] += Decimal(item["result"]["uncovered_after"])
        loans.setdefault(key, {
            "key": key, "reference": item["reference"],
            "property_type": item["property_type"], "emirate": item["emirate"],
        })
    found = [
        {**loan, "amount": amounts[key]}
        for key, loan in loans.items() if amounts[key] > 0
    ]
    return sorted(found, key=lambda loan: (-loan["amount"], loan["key"]))


def _not_covered_task(test: MizanTest) -> BriefTask | None:
    loans = _uncovered_loans(test)
    if not loans:
        return None
    total = sum(loan["amount"] for loan in loans)
    # The fewest loans that hold at least half of the uncovered amount.
    half, first = Decimal(0), 0
    while half * 2 < total:
        half += loans[first]["amount"]
        first += 1
    return BriefTask(
        "loans_not_covered", "", len(loans),
        [
            {**{k: v for k, v in loan.items() if k != "key"}, "id": None}
            for loan in loans[:MAX_EXAMPLES]
        ],
        {
            "amount": total, "currency": "AED", "first_loans": first,
            "first_loans_pct": int(half * 100 / total),
            "test_id": str(test.id),
        },
        is_demo=test.is_synthetic or test.uses_demo_rates,
        keys=[_key(loan["key"]) for loan in loans],
    )


def find_tasks(
    db: Session, organization: Organization, today: date
) -> tuple[list[BriefTask], int, list[str]]:
    """Return the tasks, the number of collaterals, and the elevated ones."""

    report = get_collateral_climate_exposure_report(
        db, organization_id=organization.id,
        max_age_days=get_climate_screening_max_age_days(organization),
    )
    items = sorted(report.items, key=_collateral_order)
    oldest = today - VALUATION_MAX_AGE
    found: list[BriefTask] = []

    def add(code, records, *, key, example, **details):
        if records:
            found.append(BriefTask(
                code, "", len(records),
                [example(record) for record in records[:MAX_EXAMPLES]],
                details, keys=sorted({_key(key(r)) for r in records}),
            ))

    def add_collateral(code, wanted, **details):
        add(
            code, [item for item in items if wanted(item)],
            key=lambda item: item.collateral_id, example=_collateral, **details,
        )

    add_collateral("loan_above_value", lambda item: (
        item.credit_linkage.exposure_to_value_pct is not None
        and item.credit_linkage.exposure_to_value_pct > 100
    ))
    add_collateral("location_review", lambda item: item.location_review)
    add_collateral("location_missing", lambda item: not item.location_available)
    add_collateral("screening_needed", lambda item: item.location_available and (
        item.needs_climate_screening or item.missing_hazards
    ))
    # Only where a loan depends on the value.
    add_collateral("valuation_needed", lambda item: (
        item.allocated_exposure_by_currency and (
            item.credit_linkage.valuation_date is None
            or item.credit_linkage.valuation_date < oldest
        )
    ), max_age_days=VALUATION_MAX_AGE.days)

    issues = check_loan_collateral_integrity(
        db, organization_id=organization.id
    ).issues
    for code, severity in (
        ("record_errors", "error"), ("loans_without_collateral", "warning"),
    ):
        add(
            code, [issue for issue in issues if issue.severity == severity],
            key=lambda i: (i.code, i.loan_id, i.collateral_id),
            example=lambda i: {
                "id": str(i.loan_id), "loan_reference": i.loan_reference,
            },
        )

    test = _latest_test(db, organization.id)
    if test and (task := _not_covered_task(test)):
        found.append(task)
    if items and (
        test is None or test.is_synthetic
        or test.created_at.date() < today - STRESS_TEST_MAX_AGE
    ):
        found.append(BriefTask("stress_test_due", "", 1, [], keys=["due"]))

    order = list(TASKS)
    found.sort(key=lambda task: order.index(task.code))
    for task in found:
        task.priority = TASKS[task.code]
    elevated = [
        _key(i.collateral_id) for i in items if i.has_elevated_climate_hazard
    ]
    return found, len(items), elevated


def _record_of_today(
    db: Session, organization_id: uuid.UUID, today: date, snapshot: dict
) -> DailyBrief:
    query = select(DailyBrief).where(
        DailyBrief.organization_id == organization_id,
        DailyBrief.brief_date == today,
    )
    if record := db.scalar(query):
        return record
    record = DailyBrief(
        organization_id=organization_id, brief_date=today,
        snapshot=snapshot, narratives={},
    )
    try:
        with db.begin_nested():
            db.add(record)
        db.commit()
        return record
    except IntegrityError:
        # Somebody else opened the site at the same moment.
        db.rollback()
        return db.scalars(query).one()


def _changes(before: DailyBrief | None, now: dict[str, list[str]]) -> dict | None:
    if before is None:
        return None
    lines = []
    for code in (ELEVATED, *TASKS):
        old, new = set(before.snapshot.get(code, ())), set(now.get(code, ()))
        if code != "stress_test_due" and old != new:
            lines.append({
                "code": code, "added": len(new - old), "removed": len(old - new),
            })
    return {"since": before.brief_date, "lines": lines}


def get_brief(
    db: Session, organization: Organization, today: date | None = None
) -> Brief:
    today = today or uae_today()
    organization_id = organization.id
    tasks, collateral_count, elevated = find_tasks(db, organization, today)
    now = {task.code: task.keys for task in tasks} | {ELEVATED: elevated}
    record = _record_of_today(db, organization_id, today, now)
    before = db.scalar(
        select(DailyBrief)
        .where(
            DailyBrief.organization_id == organization_id,
            DailyBrief.brief_date < today,
        )
        .order_by(DailyBrief.brief_date.desc()).limit(1)
    )
    put_aside = {
        row.code: row for row in db.scalars(
            select(HiddenBriefTask).where(
                HiddenBriefTask.organization_id == organization_id,
                HiddenBriefTask.hidden_until > today,
            )
        )
    }
    shown, hidden = [], []
    for task in tasks:
        row = put_aside.get(task.code)
        if row and set(task.keys) <= set(row.keys):
            hidden.append({
                "code": task.code, "count": task.count,
                "hidden_until": row.hidden_until,
            })
        else:
            shown.append(task)
    return Brief(
        today, collateral_count, shown, hidden, _changes(before, now), record
    )


def hide_task(
    db: Session,
    organization: Organization,
    *,
    user_id: uuid.UUID,
    code: str,
    action: str,
    today: date | None = None,
) -> None:
    """Put a task aside for a while, or bring it back with action 'show'."""

    today = today or uae_today()
    organization_id = organization.id
    tasks, _, _ = find_tasks(db, organization, today)
    task = next((task for task in tasks if task.code == code), None)
    if task is None:
        raise BriefTaskNotFoundError(code)

    row = db.scalar(
        select(HiddenBriefTask).where(
            HiddenBriefTask.organization_id == organization_id,
            HiddenBriefTask.code == code,
        )
    )
    if row is None:
        row = HiddenBriefTask(
            id=uuid.uuid4(), organization_id=organization_id, code=code
        )
        db.add(row)
    row.hidden_until = today + timedelta(days=HIDE_DAYS.get(action, 0))
    row.keys = task.keys
    record_audit_event(
        db, organization_id=organization_id, actor_user_id=user_id,
        action="brief_task.updated", entity_type="brief_task", entity_id=row.id,
        after_data={
            "task": code, "action": action, "records": task.count,
            "hidden_until": row.hidden_until.isoformat(),
        },
    )
    db.commit()
