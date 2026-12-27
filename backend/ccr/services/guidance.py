"""Fixed rules that say what a record needs next."""

import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ccr.models import AuditLog, Loan, LoanCollateral, Organization, User
from ccr.services.ai_budget import AI_CALL_ACTION
from ccr.services.climate_screening_policy import (
    get_climate_screening_max_age_days,
)
from ccr.services.collateral_climate_exposure import (
    CollateralClimateExposure,
    get_collateral_climate_exposure_report,
)
from ccr.services.daily_brief import VALUATION_MAX_AGE
from ccr.services.loan_collateral_integrity import (
    check_loan_collateral_integrity,
)
from ccr.services.loan_register import ENDED_LOAN_STATUSES

MATURITY_NOTICE = timedelta(days=90)
WEEK = timedelta(days=7)


def exposure_of(
    db: Session, organization: Organization, collateral_id: uuid.UUID
) -> CollateralClimateExposure | None:
    items = get_collateral_climate_exposure_report(
        db, organization_id=organization.id, collateral_id=collateral_id,
        max_age_days=get_climate_screening_max_age_days(organization),
    ).items
    return items[0] if items else None


def collateral_steps(item: CollateralClimateExposure, today: date) -> list[str]:
    """The most important first."""

    credit = item.credit_linkage
    old_valuation = (
        credit.valuation_date is not None
        and credit.valuation_date < today - VALUATION_MAX_AGE
    )
    checks = (
        ("above_value", (credit.exposure_to_value_pct or 0) > 100),
        ("add_location", not item.location_available),
        ("check_location", bool(item.location_review)),
        ("screen", item.location_available and bool(
            item.needs_climate_screening or item.missing_hazards
        )),
        ("add_valuation", credit.valuation_date is None),
        ("renew_valuation", old_valuation),
        ("high_hazard", item.has_elevated_climate_hazard),
    )
    return [code for code, applies in checks if applies]


def collateral_facts(item: CollateralClimateExposure, steps: list[str]) -> dict:
    credit = item.credit_linkage
    return {
        "reference": item.external_reference,
        "property_type": item.property_type, "emirate": item.region,
        "is_demo": item.is_synthetic,
        "hazards": [
            {"hazard": h.hazard, "level": h.level} for h in item.hazards
        ],
        "missing_hazards": list(item.missing_hazards),
        "screening_age_days": item.screening_age_days,
        "loan_count": len(item.loan_allocations),
        "allocated_loan_amounts": {
            currency: str(amount)
            for currency, amount in item.allocated_exposure_by_currency.items()
        },
        "valuation_amount": (
            None if credit.valuation_amount is None else str(credit.valuation_amount)
        ),
        "loan_to_value_pct": (
            None if credit.exposure_to_value_pct is None
            else str(credit.exposure_to_value_pct)
        ),
        "steps": steps,
    }


def loan_guidance(
    db: Session, organization: Organization, loan: Loan, today: date
) -> tuple[list[str], dict]:
    """Return why the loan needs follow-up, and the facts behind it."""

    linked = db.scalars(
        select(LoanCollateral.collateral_id).where(
            LoanCollateral.organization_id == organization.id,
            LoanCollateral.loan_id == loan.id,
        )
    ).all()
    items = [
        item for collateral_id in dict.fromkeys(linked)
        if (item := exposure_of(db, organization, collateral_id))
    ]
    per_item = {
        item.external_reference: collateral_steps(item, today) for item in items
    }
    needs = Counter(step for steps in per_item.values() for step in steps)
    issues = {
        issue.code for issue in check_loan_collateral_integrity(
            db, organization_id=organization.id
        ).issues if issue.loan_id == loan.id
    }
    ended = loan.status in ENDED_LOAN_STATUSES
    days_left = (loan.maturity_date - today).days if loan.maturity_date else None
    checks = (
        ("record_conflict", bool(issues - {"ACTIVE_LOAN_WITHOUT_COLLATERAL"})),
        ("defaulted", loan.status == "defaulted"),
        ("no_collateral", "ACTIVE_LOAN_WITHOUT_COLLATERAL" in issues),
        ("past_maturity", not ended and days_left is not None and days_left < 0),
        ("matures_soon", not ended and days_left is not None
         and 0 <= days_left <= MATURITY_NOTICE.days),
        ("above_value", not ended and needs["above_value"] > 0),
        ("property_not_screened", not ended and (
            needs["screen"] + needs["add_location"] > 0
        )),
        ("property_location", not ended and needs["check_location"] > 0),
        ("property_valuation", not ended and (
            needs["add_valuation"] + needs["renew_valuation"] > 0
        )),
        ("high_hazard", not ended and needs["high_hazard"] > 0),
    )
    steps = [code for code, applies in checks if applies]
    return steps, {
        "status": loan.status, "currency": loan.currency,
        "is_demo": loan.is_synthetic,
        "outstanding_balance": str(loan.outstanding_balance),
        "days_to_maturity": abs(days_left) if days_left is not None else None,
        "properties": [
            {
                "reference": item.external_reference,
                "property_type": item.property_type, "emirate": item.region,
                "high_hazards": [h.hazard for h in item.hazards if h.is_elevated],
                "loan_to_value_pct": (
                    None if item.credit_linkage.exposure_to_value_pct is None
                    else str(item.credit_linkage.exposure_to_value_pct)
                ),
                "needs": per_item[item.external_reference],
            }
            for item in items[:10]
        ],
        "steps": steps,
    }


# Recorded for security and cost. They change nothing in the records.
NOT_WORK = (
    "user.signed_in", "user.signed_out", "user.sign_in_failed",
    "user.code_failed", AI_CALL_ACTION,
)


def audit_week(
    db: Session, organization_id: uuid.UUID, now: datetime | None = None
) -> dict:
    """Who changed what in the last 7 days."""

    now = now or datetime.now(timezone.utc)
    rows = db.execute(
        select(User.shown_name, AuditLog.actor_user_id, AuditLog.action, func.count())
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .where(
            AuditLog.organization_id == organization_id,
            AuditLog.created_at >= now - WEEK,
            AuditLog.action.not_in(NOT_WORK),
        )
        .group_by(User.id, AuditLog.actor_user_id, AuditLog.action)
    ).all()
    people: dict = {}
    for name, user_id, action, count in rows:
        person = people.setdefault(
            user_id, {"name": name, "count": 0, "actions": {}}
        )
        person["count"] += count
        person["actions"][action] = count
    ordered = sorted(people.values(), key=lambda p: (-p["count"], p["name"] or ""))
    for person in ordered:
        person["actions"] = dict(
            sorted(person["actions"].items(), key=lambda a: (-a[1], a[0]))
        )
    return {"count": sum(p["count"] for p in ordered), "people": ordered}
