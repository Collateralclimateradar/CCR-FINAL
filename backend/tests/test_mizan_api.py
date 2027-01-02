"""Mizan from the uploaded files to the saved, unchangeable result."""

import csv
import io
from datetime import date
from decimal import Decimal as D

import pytest
from alembic import command
from alembic.config import Config
from openpyxl import load_workbook
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from ccr.core.config import get_settings
from ccr.services.cell_values import date_of, decimal_of
from ccr.services.mizan_demo import demo_file, demo_portfolio_rows, demo_rate_rows
from ccr.services.mizan_files import (
    MizanFileError,
    read_portfolio,
    read_rates,
)
from ccr.services.mizan_tests import run_test
from tests.support import org_url

TODAY = date(2026, 12, 24)
HEADER = [
    "property_reference", "property_type", "emirate", "property_value",
    "valuation_date", "loan_amount", "loan_reference", "currency",
    "storm_surge_zone",
]
GOOD = ["P-1", "villa", "Dubai", "3,000,000", "2026-09-01", "2400000", "L-1", "AED", "3"]


def as_csv(rows):
    output = io.StringIO()
    csv.writer(output).writerows(rows)
    return output.getvalue().encode()


def run(*rows, header=HEADER, rates=None):
    return run_test(
        hazard="storm_surge", portfolio=("p.csv", as_csv([header, *rows])),
        rates=("r.csv", as_csv(rates)) if rates else None, today=TODAY,
    )


def changed(**values):
    row = list(GOOD)
    for name, value in values.items():
        row[HEADER.index(name)] = value
    return row


def only(outcome):
    (item,) = outcome["items"]
    return item


def test_the_published_example_in_dirhams():
    item = only(run(GOOD))
    assert item["shock_pct"] == "33"
    assert item["result"]["loss"] == "990000.00"
    assert item["result"]["value_after"] == "2010000.00"
    assert item["result"]["uncovered_after"] == "390000.00"
    assert item["warnings"] == []


@pytest.mark.parametrize("values,reason", [
    ({"property_reference": ""}, "REFERENCE_MISSING"),
    ({"property_value": ""}, "VALUE_MISSING"),
    ({"property_value": "0"}, "VALUE_NOT_VALID"),
    ({"property_value": "-5"}, "VALUE_NOT_VALID"),
    ({"property_value": "1.234.567,00"}, "VALUE_NOT_VALID"),
    ({"property_value": "3 million"}, "VALUE_NOT_VALID"),
    ({"loan_amount": ""}, "LOAN_AMOUNT_NOT_VALID"),
    ({"loan_amount": "NaN"}, "LOAN_AMOUNT_NOT_VALID"),
    ({"currency": "USD"}, "CURRENCY_NOT_AED"),
    ({"currency": ""}, "CURRENCY_MISSING"),
    ({"storm_surge_zone": ""}, "ZONE_MISSING"),
    ({"storm_surge_zone": "6"}, "ZONE_NOT_VALID"),
    ({"storm_surge_zone": "-3"}, "ZONE_NOT_VALID"),
    ({"storm_surge_zone": "3.5"}, "ZONE_NOT_VALID"),
    ({"property_type": ""}, "PROPERTY_TYPE_MISSING"),
    # Villa or apartment? The rates differ, so it is not guessed.
    ({"property_type": "Residential"}, "PROPERTY_TYPE_WITHOUT_RATE"),
    ({"property_type": "Equipment"}, "NOT_REAL_ESTATE"),
])
def test_an_unclear_row_is_left_out_with_its_reason(values, reason):
    outcome = run(changed(**values), ["P-2", *GOOD[1:6], "L-2", *GOOD[7:]])
    bad, good = outcome["items"]
    assert reason in bad["reasons"] and bad["result"] is None
    assert good["result"]["loss"] == "990000.00"
    assert outcome["summary"]["calculated_count"] == 1
    assert outcome["summary"]["totals"]["value_before"] == "3000000.00"


@pytest.mark.parametrize("values,warning", [
    ({"valuation_date": "2025-12-23"}, "VALUATION_OLD"),
    ({"valuation_date": ""}, "VALUATION_DATE_MISSING"),
    ({"valuation_date": "03/04/2026"}, "VALUATION_DATE_UNCLEAR"),
    ({"valuation_date": "2027-01-01"}, "VALUATION_DATE_IN_FUTURE"),
    ({"emirate": "Somewhere"}, "EMIRATE_NOT_KNOWN"),
    ({"loan_amount": "3000000.01"}, "LOAN_ABOVE_VALUE"),
])
def test_a_warning_does_not_change_the_loss(values, warning):
    item = only(run(changed(**values)))
    assert item["warnings"] == [warning]
    assert item["result"]["loss"] == "990000.00"


def test_the_location_is_compared_with_the_written_emirate():
    header = [*HEADER, "latitude", "longitude"]
    rows = [
        ["A", *GOOD[1:6], "", *GOOD[7:], "25.2048", "55.2708"],
        ["B", *GOOD[1:6], "", *GOOD[7:], "24.4539", "54.3773"],
        ["C", *GOOD[1:6], "", *GOOD[7:], "10", "10"],
    ]
    assert [i["warnings"] for i in run(*rows, header=header)["items"]] == [
        [], ["LOCATION_IN_OTHER_EMIRATE"], ["LOCATION_OUTSIDE_UAE"],
    ]


def test_every_emirate_in_the_demo_is_where_it_says():
    summary = run_test(
        hazard="storm_surge", portfolio=("p.xlsx", demo_file("collateral")),
        rates=None, today=TODAY,
    )["summary"]
    assert not any(name.startswith(("LOCATION", "EMIRATE")) for name in summary["warnings"])
    assert len(summary["groups"]["emirate"]) >= 6


@pytest.mark.parametrize("ltv", ["0.8", "80", "80%"])
def test_a_missing_value_is_worked_out_from_the_loan_to_value(ltv):
    header = [*HEADER, "loan_to_value_ratio"]
    item = only(run([*changed(property_value=""), ltv], header=header))
    assert item["result"]["value_before"] == "3000000.00"
    assert item["value_is_derived"] and "VALUE_DERIVED" in item["warnings"]


def test_an_unclear_loan_to_value_column_is_not_used():
    header = [*HEADER, "ltv"]
    a = [*changed(property_value=""), "0.8"]
    b = ["P-2", *a[1:6], "L-2", *a[7:9], "80"]
    assert all(i["reasons"] == ["VALUE_MISSING"] for i in run(a, b, header=header)["items"])


def test_a_loan_to_value_that_contradicts_the_amounts_is_reported():
    header = [*HEADER, "ltv"]
    assert only(run([*GOOD, "0.5"], header=header))["warnings"] == ["LTV_DOES_NOT_MATCH"]


def test_a_shared_loan_is_left_out_as_a_whole():
    second = ["P-2", *GOOD[1:]]
    second[8] = ""
    first, other = run(GOOD, second)["items"]
    assert first["reasons"] == ["OTHER_PROPERTY_OF_LOAN_LEFT_OUT"]
    assert other["reasons"] == ["ZONE_MISSING"]


def test_different_balances_for_one_loan_are_not_guessed():
    second = ["P-2", *GOOD[1:]]
    second[5] = "1"
    assert all(i["reasons"] == ["LOAN_BALANCES_DIFFER"] for i in run(GOOD, second)["items"])


def test_a_missing_balance_is_not_called_a_different_one():
    second = ["P-2", *GOOD[1:]]
    second[5] = ""
    first, other = run(GOOD, second)["items"]
    assert first["reasons"] == ["OTHER_PROPERTY_OF_LOAN_LEFT_OUT"]
    assert other["reasons"] == ["LOAN_AMOUNT_NOT_VALID"]


def test_a_repeated_property_is_never_counted_twice():
    second = [*GOOD[:6], "L-2", *GOOD[7:]]
    assert all(i["reasons"] == ["REFERENCE_REPEATED"] for i in run(GOOD, second)["items"])


RATES = [["hazard", "zone", "property_type", "shock_pct"], ["storm surge", "3", "Villa", "20"]]


def test_the_banks_own_rates_are_used():
    outcome = run(GOOD, rates=RATES)
    assert only(outcome)["result"]["loss"] == "600000.00"
    assert outcome["uses_demo_rates"] is False and outcome["summary"]["range"] is None
    assert only(run(changed(storm_surge_zone="4"), rates=RATES))["reasons"] == ["NO_RATE_FOR_ZONE"]


def test_a_type_that_only_the_bank_knows_works_in_both_files():
    rates = [*RATES, ["storm surge", "3", "Labour Camp", "12.5"]]
    item = only(run(changed(property_type="labour camp"), rates=rates))
    assert item["result"]["loss"] == "375000.00"


@pytest.mark.parametrize("rows,message", [
    ([RATES[0], ["storm surge", "3", "villa", "0.33"]], "All rates are 1 or less"),
    ([RATES[0], ["storm surge", "3", "villa", "101"]], "Row 2"),
    ([RATES[0], ["storm surge", "9", "villa", "10"]], "Row 2"),
    ([RATES[0], ["fire", "3", "villa", "10"]], "Row 2"),
    ([*RATES, RATES[1]], "Row 3 of the rates file repeats"),
    ([RATES[0]], "no rates"),
    ([["zone", "shock_pct"], ["1", "2"]], "needs these columns"),
    ([[*RATES[0], "low_pct"], [*RATES[1], "1"]], "both low_pct and high_pct"),
    ([[*RATES[0], "low_pct", "high_pct"], [*RATES[1], "30", "40"]], "not in order"),
])
def test_one_bad_rate_rejects_the_rates_file(rows, message):
    with pytest.raises(MizanFileError, match=message):
        read_rates("r.csv", as_csv(rows))


@pytest.mark.parametrize("typed,others", [("33", "0.4125"), ("33%", "0.4125")])
def test_percentage_cells_among_plain_rates_are_refused(typed, others):
    """Excel shows both as percent, but stores 41.25% as 0.4125."""

    rows = [
        RATES[0], ["storm surge", "3", "villa", typed],
        ["storm surge", "4", "villa", others],
    ]
    with pytest.raises(MizanFileError, match="Row 3 .* between 0 and 1"):
        read_rates("r.csv", as_csv(rows))


def test_a_rate_below_one_percent_can_be_written_with_its_sign():
    rows = [
        RATES[0], ["storm surge", "1", "villa", "0.5%"],
        ["storm surge", "2", "villa", "0"], ["storm surge", "3", "villa", "33"],
    ]
    for table in (rows, rows[:2]):
        rates = read_rates("r.csv", as_csv(table)).rates
        assert rates["storm_surge", 1, "villa"]["central"] == D("0.5")


def test_the_range_surrounds_the_result():
    summary = run(GOOD)["summary"]
    low, high = (D(summary["range"][c]["loss"]) for c in ("low", "high"))
    assert low < D(summary["totals"]["loss"]) < high


def test_two_columns_for_one_detail_are_refused():
    with pytest.raises(MizanFileError, match="more than one column"):
        run([*GOOD, "5"], header=[*HEADER, "market value"])


def test_a_file_without_zones_says_so():
    with pytest.raises(MizanFileError, match="no flood zone column"):
        run(GOOD[:8], header=HEADER[:8])


def test_numbers_and_dates_are_read_strictly():
    assert decimal_of("١٬٢٥٠٬٠٠٠٫٥") == D("1250000.5")
    assert decimal_of("12,50") is None and decimal_of("1e5") is None
    assert date_of("2026-02-30") == (None, False)
    assert date_of("2026-11-24 00:00:00") == (date(2026, 11, 24), False)


def test_the_same_inputs_give_the_same_result():
    one, two = run(GOOD), run(GOOD)
    assert one == two
    assert run(changed(property_value="3000000.01"))["input_sha256"] != one["input_sha256"]


# ---------- API ----------


def upload(rows=None, **data):
    content = as_csv(rows) if rows else demo_file("collateral")
    name = "p.csv" if rows else "p.xlsx"
    return {
        "files": {"portfolio": (name, content)},
        "data": {"hazard": "storm_surge", "is_synthetic": "true", "name": "Q4", **data},
    }


def test_a_test_is_saved_read_and_exported(api_env):
    bank = api_env.bank()
    headers = api_env.headers(bank, "analyst")
    url = org_url(bank, "/mizan-tests")
    api = api_env.client

    preview = api.post(f"{url}/preview", headers=headers, **upload())
    assert preview.status_code == 200, preview.text
    assert len(preview.json()["left_out"]) == 2
    assert api.get(url, headers=headers).json() == []

    created = api.post(url, headers=headers, **upload())
    assert created.status_code == 201, created.text
    test = api.get(f"{url}/{created.json()['id']}", headers=headers).json()
    assert test["is_unchanged"] is True and test["uses_demo_rates"] is True
    assert test["summary"] == preview.json()["summary"]
    assert test["created_by"] == "Test analyst"

    items = api.get(f"{url}/{test['id']}/items", headers=headers)
    total = test["summary"]["totals"]
    assert int(items.headers["X-Total-Count"]) == total["count"] == 25
    for name in ("loss", "loan_amount", "uncovered_after"):
        assert sum(D(i["result"][name]) for i in items.json()) == D(total[name])
        for groups in test["summary"]["groups"].values():
            assert sum(D(g[name]) for g in groups.values()) == D(total[name])

    export = api.get(f"{url}/{test['id']}/export", headers=headers)
    book = load_workbook(io.BytesIO(export.content))
    assert book.sheetnames == [
        "Test", "Totals", "Range", "Uncovered loans", "Properties", "Left out",
        "Rates",
    ]
    header, first, *_ = book["Totals"].iter_rows(values_only=True)
    assert D(str(dict(zip(header, first))["loss"])) == D(total["loss"])
    assert book["Properties"].max_row == 26 and book["Left out"].max_row == 3

    audit = api.get(org_url(bank, "/audit-logs"), headers=headers).json()
    assert audit[0]["action"] == "mizan_test.created"


def test_uncovered_loans_are_listed_and_exported_once_each(api_env):
    bank = api_env.bank()
    headers = api_env.headers(bank)
    url = org_url(bank, "/mizan-tests")
    test = api_env.client.post(url, headers=headers, **upload()).json()
    path = f"{url}/{test['id']}/uncovered-loans"

    found = api_env.client.get(path, headers=headers)
    loans = found.json()
    assert found.headers["X-Total-Count"] == str(len(loans)) == "12"
    amounts = [D(loan["uncovered_after"]) for loan in loans]
    assert amounts == sorted(amounts, reverse=True)
    assert sum(amounts) == D(test["summary"]["totals"]["uncovered_after"])
    for loan in loans:
        assert D(loan["loan_balance"]) - D(loan["value_after"]) == D(
            loan["uncovered_after"]
        )
    (shared,) = [x for x in loans if x["loan_reference"] == "LN-23"]
    assert shared["properties"] == ["DEMO-023", "DEMO-024"]
    assert D(shared["loan_balance"]) == 6_200_000
    # 46% of 5,000,000 and 2.4% of 2,800,000 are lost.
    assert D(shared["uncovered_after"]) == D("767200")

    page = api_env.client.get(f"{path}?limit=5&offset=10", headers=headers)
    assert page.json() == loans[10:]
    other = api_env.headers(api_env.bank("Other"))
    assert api_env.client.get(path, headers=other).status_code in (403, 404)

    export = api_env.client.get(f"{url}/{test['id']}/export", headers=headers)
    book = load_workbook(io.BytesIO(export.content))
    header, *rows = book["Uncovered loans"].iter_rows(values_only=True)
    rows = [dict(zip(header, row)) for row in rows]
    assert [row["loan_reference"] for row in rows] == [
        loan["loan_reference"] for loan in loans
    ]
    assert [D(str(row["uncovered_after"])) for row in rows] == amounts
    header, *rows = book["Range"].iter_rows(values_only=True)
    rows = {row[0]: dict(zip(header, row)) for row in rows}
    assert list(rows) == ["low", "central", "high"]
    summary = test["summary"]
    for case, line in {**summary["range"], "central": summary["totals"]}.items():
        for name in ("loss", "loss_pct", "uncovered_after"):
            assert D(str(rows[case][name])) == D(line[name])


def test_an_export_without_a_range_or_a_gap_still_opens(api_env):
    bank = api_env.bank()
    headers = api_env.headers(bank)
    url = org_url(bank, "/mizan-tests")
    request = upload([HEADER, changed(loan_amount="1")])
    request["files"]["rates"] = ("r.csv", as_csv(RATES))
    test = api_env.client.post(url, headers=headers, **request).json()
    path = f"{url}/{test['id']}"
    assert api_env.client.get(f"{path}/uncovered-loans", headers=headers).json() == []
    export = api_env.client.get(f"{path}/export", headers=headers)
    book = load_workbook(io.BytesIO(export.content))
    assert "Range" not in book.sheetnames
    assert book["Uncovered loans"].max_row == 1


def test_a_formula_in_the_file_stays_text(api_env):
    bank = api_env.bank()
    headers = api_env.headers(bank)
    url = org_url(bank, "/mizan-tests")
    rows = [HEADER, changed(property_reference='=HYPERLINK("http://x")\x01')]
    test = api_env.client.post(url, headers=headers, **upload(rows)).json()
    export = api_env.client.get(f"{url}/{test['id']}/export", headers=headers)
    cell = load_workbook(io.BytesIO(export.content))["Properties"]["B2"]
    assert cell.data_type == "s"


def test_demo_rates_are_never_used_on_real_data(api_env):
    bank = api_env.bank()
    headers = api_env.headers(bank)
    url = org_url(bank, "/mizan-tests")
    response = api_env.client.post(url, headers=headers, **upload(is_synthetic="false"))
    assert response.status_code == 422
    # Uploading the demo file does not make the rates official.
    request = upload(is_synthetic="false")
    request["files"]["rates"] = ("r.xlsx", demo_file("rates"))
    assert api_env.client.post(url, headers=headers, **request).status_code == 422
    assert api_env.client.get(url, headers=headers).json() == []


def test_roles(api_env):
    bank = api_env.bank()
    url = org_url(bank, "/mizan-tests")
    post = api_env.client.post
    assert post(url, headers=api_env.headers(bank, "viewer"), **upload()).status_code == 403
    platform = api_env.headers(bank, "platform_admin")
    assert post(url, headers=platform, **upload(is_synthetic="false")).status_code == 403
    assert post(url, headers=platform, **upload()).status_code == 201


def test_nothing_is_saved_when_no_property_can_be_calculated(api_env):
    bank = api_env.bank()
    response = api_env.client.post(
        org_url(bank, "/mizan-tests"), headers=api_env.headers(bank),
        **upload([HEADER, changed(currency="USD")]),
    )
    assert response.status_code == 422


def test_demo_files_can_be_uploaded_again(api_env):
    bank = api_env.bank()
    headers = api_env.headers(bank)
    for name in ("collateral", "rates"):
        response = api_env.client.get(org_url(bank, f"/mizan-tests/demo-files/{name}"), headers=headers)
        assert response.status_code == 200
    table = read_rates("r.xlsx", response.content)
    assert len(table.rates) == len(demo_rate_rows()) - 1 == 70
    rows = read_portfolio("p.xlsx", demo_file("collateral"), rates=table,
                          hazard="rainfall_flood", today=TODAY)
    assert len(rows) == len(demo_portfolio_rows()) - 1


def test_the_database_refuses_to_change_a_saved_test(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'mizan.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    try:
        config = Config("alembic.ini")
        config.set_main_option("script_location", "migrations")
        command.upgrade(config, "head")
        engine = create_engine(url)
        with engine.begin() as db:
            db.execute(text(
                "INSERT INTO mizan_tests (id, organization_id, created_by_user_id, name, "
                "hazard, is_synthetic, uses_demo_rates, method_version, input_sha256, "
                "result_sha256, summary, rates, items, created_at) VALUES ('1','1','1','n',"
                "'storm_surge',1,1,'m','i','r','{}','[]','[]','2026-12-24')"
            ))
        for statement in ("UPDATE mizan_tests SET name='x'", "DELETE FROM mizan_tests"):
            with pytest.raises(DBAPIError, match="append-only"), engine.begin() as db:
                db.execute(text(statement))
        engine.dispose()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
