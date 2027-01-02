"""Run, save, read and export Mizan stress tests."""

import hashlib
import io
import json
import uuid
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from sqlalchemy.orm import Session

from ccr.models import MizanTest
from ccr.services.audit import record_audit_event
from ccr.services.coverage_plan import uncovered_loans
from ccr.services.mizan_check import check
from ccr.services.mizan_demo import demo_file
from ccr.services.mizan_engine import CASES, METHOD_VERSION, add_up, calculate
from ccr.services.mizan_files import MizanFileError, read_portfolio, read_rates
from ccr.services.mizan_records import Register, rows_of

_UAE_TIME = timezone(timedelta(hours=4))


def uae_today() -> date:
    return datetime.now(_UAE_TIME).date()


def _plain(value):
    """Only text, numbers without fractions, booleans, lists and objects."""

    if isinstance(value, Decimal):
        return f"{value:f}"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def fingerprint(value) -> str:
    text = json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _groups(rows, results, key) -> dict[str, dict]:
    members = defaultdict(list)
    for row, result in zip(rows, results):
        members[key(row)].append(result)
    return {name: add_up(group) for name, group in sorted(members.items())}


def run_test(
    *,
    hazard: str,
    portfolio: tuple[str, bytes] | Register,
    rates: tuple[str, bytes] | None,
    today: date | None = None,
) -> dict:
    """Calculate and check a test.

    portfolio: a file, or what is recorded in CCR. rates None: the demo rates.
    """

    today = today or uae_today()
    demo_rates = read_rates("rates.xlsx", demo_file("rates"))
    table = read_rates(*rates) if rates else demo_rates
    options = {"rates": table, "hazard": hazard, "today": today}
    from_records = isinstance(portfolio, Register)
    if from_records:
        rows = rows_of(portfolio, **options)
        source = fingerprint(portfolio.content())
    else:
        rows = read_portfolio(*portfolio, **options)
        source = hashlib.sha256(portfolio[1]).hexdigest()

    used = [row for row in rows if not row.reasons]
    inputs = [row.as_input() for row in used]
    results = calculate(inputs)
    totals = add_up(results)
    groups = {
        "emirate": _groups(used, results, lambda r: r.emirate or "unknown"),
        "property_type": _groups(used, results, lambda r: r.property_type),
        "zone": _groups(used, results, lambda r: str(r.zone)),
    }
    check(inputs, results, totals, list(groups.values()))

    # A range only when the bank gave one for every property in the result.
    scenario_range = None
    if inputs and all({"low", "high"} <= set(i.shocks) for i in inputs):
        scenario_range = {}
        for case in ("low", "high"):
            case_results = calculate(inputs, case)
            case_totals = add_up(case_results)
            check(inputs, case_results, case_totals, [], case)
            scenario_range[case] = {
                name: case_totals[name]
                for name in ("loss", "loss_pct", "uncovered_after")
            }

    values_of_loan = Counter()
    for item in inputs:
        values_of_loan[item.loan_key] += item.value
    above_value = {
        item.row_number for item in inputs
        if item.loan_amount > values_of_loan[item.loan_key]
    }

    by_row = dict(zip((row.row_number for row in used), results))
    items = []
    for row in rows:
        result = by_row.get(row.row_number)
        if row.row_number in above_value:
            row.warnings.append("LOAN_ABOVE_VALUE")
        items.append({
            **{k: v for k, v in asdict(row).items() if k != "shocks"},
            "shock_pct": row.shocks["central"] if row.shocks else None,
            "result": (
                {k: v for k, v in asdict(result).items() if k != "row_number"}
                if result else None
            ),
        })

    summary = _plain({
        "as_of": today,
        "row_count": len(rows),
        "calculated_count": len(used),
        "left_out_count": len(rows) - len(used),
        "left_out_reasons": Counter(r for row in rows for r in row.reasons),
        "warnings": Counter(w for row in used for w in row.warnings),
        "rate_warnings": table.warnings,
        "totals": totals,
        "groups": groups,
        "range": scenario_range,
        # Older tests have no such entry. They are all from files.
        **({"from_records": True} if from_records else {}),
    })
    rate_rows = _plain(table.rows())
    items = _plain(items)
    return {
        "hazard": hazard,
        "uses_demo_rates": table.rates == demo_rates.rates,
        "method_version": METHOD_VERSION,
        "input_sha256": fingerprint({
            "method": METHOD_VERSION, "hazard": hazard,
            "portfolio": source,
            "rates": rate_rows,
        }),
        "result_sha256": fingerprint([hazard, summary, rate_rows, items]),
        "summary": summary,
        "rates": rate_rows,
        "items": items,
    }


def save_test(
    db: Session,
    outcome: dict,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    name: str,
    is_synthetic: bool,
) -> MizanTest:
    if not outcome["summary"]["calculated_count"]:
        raise MizanFileError("No property could be calculated.")
    if outcome["uses_demo_rates"] and not is_synthetic:
        raise MizanFileError("Demo rates can only be used with demo data.")

    test = MizanTest(
        id=uuid.uuid4(), organization_id=organization_id,
        created_by_user_id=user_id, name=name, is_synthetic=is_synthetic,
        **outcome,
    )
    db.add(test)
    record_audit_event(
        db, organization_id=organization_id, actor_user_id=user_id,
        action="mizan_test.created", entity_type="mizan_test", entity_id=test.id,
        after_data={
            "name": name, "hazard": test.hazard, "is_synthetic": is_synthetic,
            "uses_demo_rates": test.uses_demo_rates,
            "calculated_count": test.summary["calculated_count"],
            "left_out_count": test.summary["left_out_count"],
            "input_sha256": test.input_sha256,
            "result_sha256": test.result_sha256,
        },
    )
    db.commit()
    return test


def is_unchanged(test: MizanTest) -> bool:
    return test.result_sha256 == fingerprint(
        [test.hazard, test.summary, test.rates, test.items]
    )


_ITEM_COLUMNS = (
    "row_number", "reference", "property_type", "emirate", "loan_reference",
    "zone", "value_is_derived", "value_date", "loan_balance", "shock_pct",
)
_RESULT_COLUMNS = (
    "value_before", "loss", "value_after", "loan_amount", "uncovered_before",
    "uncovered_after", "ltv_before", "ltv_after",
)
_TEXT_COLUMNS = {"reference", "property_type", "emirate", "loan_reference", "value_date"}


def export_test(test: MizanTest) -> bytes:
    book = Workbook(write_only=True)

    def add(title: str, header: list[str], rows: list[list], text_columns=()):
        sheet = book.create_sheet(title)
        sheet.freeze_panes = "A2"
        sheet.append(header)
        for row in rows:
            cells = []
            for name, value in zip(header, row):
                is_text = name in text_columns
                if isinstance(value, str) and not is_text:
                    value = Decimal(value)
                if isinstance(value, str):
                    value = ILLEGAL_CHARACTERS_RE.sub("", value)
                cell = WriteOnlyCell(sheet, value=value)
                if isinstance(value, str):
                    # Keep text as text, even when it looks like a formula.
                    cell.data_type = "s"
                elif isinstance(value, Decimal):
                    cell.number_format = "#,##0.00##"
                cells.append(cell)
            sheet.append(cells)

    summary = test.summary
    facts = [
        ["name", test.name], ["hazard", test.hazard],
        ["demo_data", "yes" if test.is_synthetic else "no"],
        ["demo_rates_not_official", "yes" if test.uses_demo_rates else "no"],
        ["calculated_at_utc", test.created_at.isoformat()],
        ["method_version", test.method_version],
        ["source", "records in CCR" if summary.get("from_records") else "file"],
        ["rows_in_file", str(summary["row_count"])],
        ["calculated", str(summary["calculated_count"])],
        ["left_out", str(summary["left_out_count"])],
        ["input_sha256", test.input_sha256],
        ["result_sha256", test.result_sha256],
        ["notice", "Applies the bank's rates to the bank's records. It is not "
         "a forecast, a valuation or a statement of regulatory compliance."],
    ]
    add("Test", ["detail", "content"], facts, ("detail", "content"))

    names = list(summary["totals"])
    add(
        "Totals", ["group", "member", *names],
        [["all", "all", *summary["totals"].values()]] + [
            [group, member, *(line[name] for name in names)]
            for group, members in summary["groups"].items()
            for member, line in members.items()
        ],
        ("group", "member"),
    )
    if summary["range"]:
        names = ["loss", "loss_pct", "uncovered_after"]
        cases = {**summary["range"], "central": summary["totals"]}
        add(
            "Range", ["rates", *names],
            [
                [case, *(cases[case][name] for name in names)]
                for case in CASES
            ],
            ("rates",),
        )
    add(
        "Uncovered loans",
        ["loan_reference", "properties", "property_types", "emirates",
         "loan_balance", "value_after", "uncovered_after"],
        [
            [
                loan.loan_reference, "; ".join(loan.properties),
                "; ".join(loan.property_types), "; ".join(loan.emirates),
                loan.loan_balance, loan.value_after, loan.amount,
            ]
            for loan in uncovered_loans(test)
        ],
        ("loan_reference", "properties", "property_types", "emirates"),
    )
    add(
        "Properties", [*_ITEM_COLUMNS, *_RESULT_COLUMNS, "warnings"],
        [
            [
                *(item[name] for name in _ITEM_COLUMNS),
                *(item["result"][name] for name in _RESULT_COLUMNS),
                "; ".join(item["warnings"]),
            ]
            for item in test.items if item["result"]
        ],
        (*_TEXT_COLUMNS, "warnings"),
    )
    add(
        "Left out", ["row_number", "reference", "reasons"],
        [
            [item["row_number"], item["reference"], "; ".join(item["reasons"])]
            for item in test.items if not item["result"]
        ],
        ("reference", "reasons"),
    )
    add(
        "Rates", ["hazard", "zone", "property_type", "low", "central", "high"],
        [
            [rate[k] for k in ("hazard", "zone", "property_type", "low", "central", "high")]
            for rate in test.rates
        ],
        ("hazard", "property_type"),
    )
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()
