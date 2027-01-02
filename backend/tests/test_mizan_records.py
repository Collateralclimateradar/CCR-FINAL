"""Mizan on the collateral and loans that are recorded in CCR."""

import csv
import io
import json
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.models import AuditLog, Collateral, Valuation
from ccr.services.mizan_demo import demo_file, demo_portfolio_rows
from tests.support import org_url


@pytest.fixture
def bank(api_env):
    class Bank:
        id = api_env.bank()
        headers = api_env.headers(id, "analyst")

        def post(self, path, headers=None, **kw):
            return api_env.client.post(
                org_url(self.id, path), headers=headers or self.headers, **kw
            )

        def run(self, path="/preview", demo=True, hazard="storm_surge", **data):
            return self.post(f"/mizan-tests{path}", data={
                "hazard": hazard, "is_synthetic": str(demo).lower(),
                "from_records": "true", **data,
            })

        def import_file(self, text, **data):
            content = text if isinstance(text, bytes) else text.encode()
            name = "c.xlsx" if isinstance(text, bytes) else "c.csv"
            found = self.post(
                "/collaterals/import/analyze", files={"file": (name, content)}
            ).json()
            mapping = {**found["mapping"], "is_synthetic": True}
            return self.post(
                "/collaterals/import", files={"file": (name, content)},
                data={"mapping": json.dumps(mapping)},
            )

        def property(self, ref, value=D("3000000"), zone=3, on=date(2026, 9, 1), **kw):
            values = {"storm_surge_zone": zone, "external_ref": ref, **kw}
            item = api_env.collateral(self.id, **values)
            if value is not None:
                api_env.add(Valuation(
                    collateral_id=item, value_amount=value, currency="AED",
                    valuation_date=on, is_synthetic=True,
                ))
            return item

        def loan(self, ref, balance, *properties, share=None, **kw):
            loan = api_env.loan(
                self.id, external_ref=ref, outstanding_balance=D(balance),
                original_amount=D(balance), **kw,
            )
            for item in properties:
                api_env.allocation(
                    self.id, loan, item, share or D(balance) / len(properties)
                )
            return loan

        def rows(self, model=Collateral):
            with Session(api_env.engine) as db:
                return db.scalars(select(model)).all()

    return Bank()


def reasons(answer):
    return {i["reference"]: i["reasons"] for i in answer.json()["left_out"]}


# ---------- The register gives the same result as the file ----------


@pytest.mark.parametrize("hazard", ["storm_surge", "rainfall_flood"])
def test_the_demo_gives_the_same_amounts_from_the_register(bank, hazard):
    response = bank.import_file(demo_file("collateral"))
    assert response.status_code == 200, response.text
    header, *lines = demo_portfolio_rows()
    lines = [dict(zip(header, line)) for line in lines]
    output = io.StringIO()
    table = csv.writer(output)
    table.writerow([
        "loan reference", "original amount", "outstanding balance", "currency",
        "origination date", "collateral reference",
    ])
    shared = [x for x in lines if x["loan_reference"] == "LN-23"]
    for line in lines:
        if line not in shared:
            table.writerow([
                line["loan_reference"], line["loan_amount"], line["loan_amount"],
                "AED", "2024-01-01", line["property_reference"],
            ])
    done = bank.post(
        "/loans/import", files={"file": ("l.csv", output.getvalue().encode())},
        data={"is_synthetic": "true"},
    ).json()
    assert done["invalid_rows"] == 0, done["issues"]
    ids = {c.external_ref: c.id for c in bank.rows()}
    bank.loan("LN-23", "6200000", *(ids[x["property_reference"]] for x in shared))

    ours = bank.run(hazard=hazard).json()["summary"]
    file = bank.post(
        "/mizan-tests/preview", files={"portfolio": ("p.xlsx", demo_file("collateral"))},
        data={"hazard": hazard, "is_synthetic": "true"},
    ).json()["summary"]
    for name in ("totals", "range", "calculated_count", "left_out_count", "left_out_reasons"):
        assert ours[name] == file[name], name
    assert ours["groups"] == file["groups"]
    assert ours["from_records"] is True and "from_records" not in file


def test_a_test_of_the_register_is_saved_and_can_be_planned(bank, api_env):
    bank.loan("L-1", "2400000", bank.property("P-1"))
    saved = bank.run("", name="Q4")
    assert saved.status_code == 201, saved.text
    url = org_url(bank.id, f"/mizan-tests/{saved.json()['id']}")
    test = api_env.client.get(url, headers=bank.headers).json()
    assert test["is_unchanged"] and test["summary"]["totals"]["uncovered_after"] == "390000.00"
    plan = bank.post(
        f"/mizan-tests/{test['id']}/coverage-plans/preview",
        json={"kind": "reduce_pct", "value": "100"},
    ).json()
    assert [x["loan_reference"] for x in plan["loans"]] == ["L-1"]
    assert api_env.client.get(f"{url}/export", headers=bank.headers).status_code == 200


def test_the_fingerprint_changes_with_the_records(bank, api_env):
    bank.loan("L-1", "2400000", bank.property("P-1"))
    first, same = (bank.run("", name="A").json()["input_sha256"] for _ in "ab")
    bank.loan("L-2", "100", bank.property("P-2"))
    assert first == same != bank.run("", name="A").json()["input_sha256"]


# ---------- What is used and what is left out ----------


def test_the_newest_valuation_is_used(bank, api_env):
    item = bank.property("P-1")
    for value, day in ((D("9"), date(2020, 1, 1)), (D("2000000"), date(2026, 10, 1))):
        api_env.add(Valuation(
            collateral_id=item, value_amount=value, currency="AED",
            valuation_date=day, is_synthetic=True,
        ))
    bank.loan("L-1", "100", item)
    assert bank.run().json()["summary"]["totals"]["value_before"] == "2000000.00"


def test_every_property_that_is_left_out_says_why(bank, api_env):
    bank.loan("L-0", "100", bank.property("GOOD"))
    bank.property("NO-LOAN")
    bank.loan("L-1", "100", bank.property("NO-VALUE", value=None))
    bank.loan("L-2", "100", bank.property("NO-ZONE", zone=None))
    bank.loan("L-3", "100", bank.property("DOLLARS"), currency="USD")
    answer = bank.run()
    assert reasons(answer) == {
        "NO-LOAN": ["LOAN_NOT_LINKED"], "NO-VALUE": ["VALUE_MISSING"],
        "NO-ZONE": ["ZONE_MISSING"], "DOLLARS": ["CURRENCY_NOT_AED"],
    }
    assert answer.json()["summary"]["calculated_count"] == 1


def test_a_property_of_several_loans_is_left_out_with_the_others_of_those_loans(bank):
    """Each loan alone would count the whole value of the property."""

    both, other, apart = (bank.property(name) for name in ("BOTH", "OTHER", "APART"))
    bank.loan("L-1", "100", both)
    bank.loan("L-2", "200", both, other)
    bank.loan("L-3", "300", apart)
    answer = bank.run()
    assert reasons(answer) == {
        "BOTH": ["PROPERTY_OF_SEVERAL_LOANS"],
        "OTHER": ["OTHER_PROPERTY_OF_LOAN_LEFT_OUT"],
    }
    assert answer.json()["summary"]["totals"]["loan_amount"] == "300.00"


def test_the_whole_balance_counts_and_a_part_without_property_is_marked(bank):
    bank.loan("L-1", "2400000", bank.property("P-1"), share=D("400000"))
    summary = bank.run().json()["summary"]
    assert summary["totals"]["loan_amount"] == "2400000.00"
    assert summary["warnings"]["LOAN_PARTLY_LINKED"] == 1


def test_a_loan_with_an_archived_property_is_left_out(bank):
    """Without one of its properties, the loan would look uncovered."""

    bank.loan("L-1", "100", bank.property("P-1"), bank.property("P-2", is_archived=True))
    bank.loan("L-2", "100", bank.property("P-3"))
    assert reasons(bank.run()) == {"P-1": ["OTHER_PROPERTY_OF_LOAN_LEFT_OUT"]}


def test_ended_loans_do_not_count(bank):
    item = bank.property("P-1")
    bank.loan("L-1", "100", item, status="closed")
    bank.loan("L-2", "200", item)
    assert bank.run().json()["summary"]["totals"]["loan_amount"] == "200.00"


def test_archived_other_kind_and_other_banks_records_are_not_read(bank, api_env):
    bank.loan("L-1", "100", bank.property("P-1"))
    bank.property("OLD", is_archived=True)
    bank.property("REAL", is_synthetic=False)
    other = api_env.bank()
    api_env.loan(other, external_ref="L-9")
    api_env.collateral(other, external_ref="THEIRS", storm_surge_zone=5)
    assert bank.run().json()["summary"]["row_count"] == 1


def test_a_register_that_is_too_large_is_refused(bank, monkeypatch):
    monkeypatch.setattr("ccr.services.mizan_records.MAX_RECORDS", 1)
    bank.property("P-1")
    bank.property("P-2")
    assert "A test can hold" in bank.run().json()["detail"]


def test_an_empty_register_and_an_unclear_request_are_refused(bank, api_env):
    answer = bank.run()
    assert answer.status_code == 422 and "no recorded" in answer.json()["detail"].lower()
    data = {"hazard": "storm_surge", "is_synthetic": "true"}
    assert bank.post("/mizan-tests/preview", data=data).status_code == 422
    both = bank.post(
        "/mizan-tests/preview", data={**data, "from_records": "true"},
        files={"portfolio": ("p.xlsx", demo_file("collateral"))},
    )
    assert both.status_code == 422
    platform = api_env.headers(bank.id, "platform_admin")
    real = bank.post(
        "/mizan-tests/preview", headers=platform,
        data={**data, "is_synthetic": "false", "from_records": "true"},
    )
    assert real.status_code == 403
    viewer = api_env.headers(bank.id, "viewer")
    assert bank.post(
        "/mizan-tests/preview", headers=viewer, data={**data, "from_records": "true"}
    ).status_code == 403


# ---------- The collateral import brings what Mizan needs ----------

HEAD = (
    "property reference,property type,property value,valuation date,currency,"
    "storm surge zone,rainfall flood zone\n"
)


def warnings(response):
    return [(i["field"], i["code"], i["severity"]) for i in response.json()["issues"]
            if i["code"] != "MISSING_COORDINATES"]


def test_the_collateral_file_brings_values_and_zones(bank):
    response = bank.import_file(f'{HEAD}P-1,villa,"3,000,000.50",2026-09-01,درهم,منطقة 3,5\n')
    assert warnings(response) == []
    (item,), (value,) = bank.rows(), bank.rows(Valuation)
    assert (item.storm_surge_zone, item.rainfall_flood_zone) == (3, 5)
    assert (value.collateral_id, value.value_amount) == (item.id, D("3000000.50"))
    assert (value.currency, value.valuation_date) == ("AED", date(2026, 9, 1))
    assert value.is_synthetic


@pytest.mark.parametrize("line,field,code", [
    ("P-1,villa,abc,2026-09-01,AED,,", "value_amount", "VALUE_NOT_IMPORTED"),
    ("P-1,villa,0,2026-09-01,AED,,", "value_amount", "VALUE_NOT_IMPORTED"),
    ("P-1,villa,100,,AED,,", "value_date", "VALUE_NOT_IMPORTED"),
    ("P-1,villa,100,2999-01-01,AED,,", "value_date", "VALUE_NOT_IMPORTED"),
    ("P-1,villa,100,2026-09-01,,,", "value_currency", "VALUE_NOT_IMPORTED"),
    ("P-1,villa,100,2026-09-01,AED,9,", "storm_surge_zone", "ZONE_NOT_IMPORTED"),
])
def test_an_unclear_value_or_zone_never_stops_the_property(bank, line, field, code):
    response = bank.import_file(HEAD + line)
    assert response.json()["imported_rows"] == 1
    assert warnings(response) == [(field, code, "warning")]
    assert bank.rows()[0].storm_surge_zone is None
    if code == "VALUE_NOT_IMPORTED":
        assert bank.rows(Valuation) == []


def test_a_value_column_in_dirhams_needs_no_currency_column(bank):
    text = "property reference,property type,property value aed,valuation date\n"
    response = bank.import_file(text + "P-1,villa,100,2026-09-01")
    assert warnings(response) == [] and bank.rows(Valuation)[0].currency == "AED"


def test_values_with_the_month_first_in_their_dates_are_not_saved(bank):
    response = bank.import_file(
        HEAD + "P-1,villa,1,03/04/2026,AED,,\nP-2,villa,1,03/25/2026,AED,,"
    )
    assert warnings(response) == [
        ("value_date", "VALUE_DATE_MONTH_FIRST", "warning")
    ] * 2
    assert len(bank.rows()) == 2 and bank.rows(Valuation) == []


def test_the_value_to_use_is_asked_when_the_file_has_two(bank):
    text = "property reference,property type,market value,appraised value\nP-1,villa,5,6"
    found = bank.post(
        "/collaterals/import/analyze", files={"file": ("c.csv", text.encode())}
    ).json()
    assert [c["needs_review"] for c in found["columns"]] == [False, False, True, False]


def test_a_sheet_of_loans_is_not_taken_for_the_collateral():
    from ccr.services.collateral_column_mapping import _choose_sheet

    loans = ["collateral id", "customer id", "currency", "value date", "value"]
    assert _choose_sheet([
        ("Loans", [loans]), ("Property", [["collateral id", "property type", "emirate"]]),
    ]) == 1


def test_a_zone_is_edited_by_hand_with_an_audit_trail(bank, api_env):
    item = bank.property("P-1", zone=None)
    url = org_url(bank.id, f"/collaterals/{item}")
    for bad in (0, 6):
        assert api_env.client.patch(
            url, headers=bank.headers, json={"storm_surge_zone": bad}
        ).status_code == 422
    done = api_env.client.patch(url, headers=bank.headers, json={"storm_surge_zone": 4})
    assert done.json()["storm_surge_zone"] == 4
    (event,) = [e for e in bank.rows(AuditLog) if e.action == "collateral.updated"]
    assert event.before_data["storm_surge_zone"] is None
    assert event.after_data["storm_surge_zone"] == 4
