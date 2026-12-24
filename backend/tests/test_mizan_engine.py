"""Mizan arithmetic, on properties of every kind and on worked examples."""

import dataclasses
import random
from decimal import Decimal as D

import pytest

from ccr.services.mizan_check import CalculationMismatchError, check
from ccr.services.mizan_engine import (
    PropertyInput,
    add_up,
    calculate,
    split_amount,
)


def prop(row, value, loan, shock, key=None):
    return PropertyInput(row, key or f"row-{row}", D(loan), D(value), {"central": D(shock)})


def run(*items):
    results = calculate(list(items))
    totals = add_up(results)
    check(list(items), results, totals, [{"all": totals}])
    return results, totals


# The expected figures were worked out by hand.
@pytest.mark.parametrize("value,loan,shock,loss,after,gap,ltv", [
    ("3000000", "2400000", "33", "990000.00", "2010000.00", "390000.00", "119.40"),  # villa
    ("1250000", "500000", "10", "125000.00", "1125000.00", "0.00", "44.44"),  # apartment
    ("85000000", "80000000", "7.5", "6375000.00", "78625000.00", "1375000.00", "101.75"),  # hotel
    ("999999.99", "999999.99", "0.0001", "1.00", "999998.99", "1.00", "100.00"),  # warehouse
    ("100", "0", "50", "50.00", "50.00", "0.00", "0.00"),  # no debt left
    ("100", "100", "0", "0.00", "100.00", "0.00", "100.00"),  # no shock
    ("0.01", "0.01", "50", "0.01", "0.00", "0.01", None),  # half a fils rounds up
])
def test_worked_examples(value, loan, shock, loss, after, gap, ltv):
    (result,), _ = run(prop(2, value, loan, shock))
    assert result.loss == D(loss)
    assert result.value_after == D(after)
    assert result.uncovered_after == D(gap)
    assert result.ltv_after == (D(ltv) if ltv else None)


def test_a_total_loss_leaves_the_whole_loan_uncovered():
    (result,), totals = run(prop(2, "500", "400", "100"))
    assert result.uncovered_after == 400 and result.ltv_after is None
    assert totals["ltv_after"] is None


def test_a_loan_that_was_already_uncovered_is_told_apart():
    _, totals = run(prop(2, "1000", "1200", "10"))
    assert (totals["uncovered_before"], totals["uncovered_after"]) == (200, 300)
    assert totals["additional_uncovered"] == 100


def test_a_loan_on_two_properties_counts_once():
    # Together they still cover the loan, although the villa alone would not.
    results, totals = run(
        prop(2, "1000000", "1200000", "50", "L1"),
        prop(3, "1000000", "1200000", "0", "L1"),
    )
    assert totals["loan_amount"] == 1200000
    assert totals["uncovered_after"] == 0
    assert [r.ltv_after for r in results] == [D("80.00")] * 2


def test_spare_cover_of_one_loan_does_not_help_another():
    _, totals = run(prop(2, "1000", "100", "0"), prop(3, "1000", "1000", "10"))
    assert totals["uncovered_after"] == 100


def test_a_split_never_loses_a_fils():
    parts = split_amount(D("100.00"), [D(1), D(1), D(1)])
    assert parts == [D("33.34"), D("33.33"), D("33.33")]


def test_random_portfolios_agree_with_the_independent_check():
    rng = random.Random(2026)
    for _ in range(150):
        balances = {}
        items = []
        for row in range(2, rng.randint(3, 40)):
            key = f"L{rng.randint(1, 15)}"
            loan = balances.setdefault(key, D(rng.randint(0, 10**11)) / 100)
            items.append(prop(
                row, D(rng.randint(1, 10**rng.randint(1, 12))) / 100, loan,
                D(rng.randint(0, 1_000_000)) / 10_000, key,
            ))
        run(*items)


@pytest.mark.parametrize("field", [
    "value_before", "loss", "value_after", "loan_amount", "uncovered_before",
    "uncovered_after", "ltv_before", "ltv_after",
])
def test_the_check_notices_one_wrong_fils(field):
    items = [prop(2, "1000", "1100", "10"), prop(3, "2000", "1900", "20")]
    results = calculate(items)
    totals = add_up(results)
    wrong = dataclasses.replace(
        results[0], **{field: getattr(results[0], field) + D("0.01")}
    )
    with pytest.raises(CalculationMismatchError):
        check(items, [wrong, results[1]], totals, [{"all": totals}])


@pytest.mark.parametrize("field", [
    "value_before", "loss", "loan_amount", "uncovered_after",
    "additional_uncovered", "loss_pct", "ltv_after", "count",
])
def test_the_check_notices_a_wrong_total(field):
    items = [prop(2, "1000", "1100", "10")]
    results = calculate(items)
    totals = add_up(results)
    with pytest.raises(CalculationMismatchError):
        check(items, results, {**totals, field: totals[field] + 1}, [{"all": totals}])
    with pytest.raises(CalculationMismatchError):
        check(items, results, totals, [{"all": {**totals, field: totals[field] + 1}}]
              if field != "additional_uncovered" else [{}])
