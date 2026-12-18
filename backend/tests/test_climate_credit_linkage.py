
"""Tests for currency-safe collateral-to-credit linkage."""

from decimal import Decimal

from ccr.services.climate_credit_linkage import (
    calculate_credit_linkage,
)


def test_calculates_exposure_to_value_using_matching_currency():
    result = calculate_credit_linkage(
        valuation_amount=Decimal("1000000.00"),
        valuation_currency="AED",
        allocated_exposure_by_currency={
            "AED": Decimal("400000.00"),
        },
    )

    assert result.status == "comparable"
    assert result.currency == "AED"
    assert result.allocated_exposure_amount == Decimal("400000.00")
    assert result.exposure_to_value_pct == Decimal("40.00")
    assert result.collateral_coverage_multiple == Decimal("2.50")


def test_does_not_combine_different_currencies():
    result = calculate_credit_linkage(
        valuation_amount=Decimal("1000000.00"),
        valuation_currency="AED",
        allocated_exposure_by_currency={
            "USD": Decimal("400000.00"),
            "EUR": Decimal("200000.00"),
        },
    )

    assert result.status == "currency_mismatch"
    assert result.allocated_exposure_amount is None
    assert result.exposure_to_value_pct is None
    assert result.collateral_coverage_multiple is None


def test_uses_only_matching_currency_when_other_currencies_exist():
    result = calculate_credit_linkage(
        valuation_amount=Decimal("1000000.00"),
        valuation_currency="AED",
        allocated_exposure_by_currency={
            "AED": Decimal("250000.00"),
            "USD": Decimal("900000.00"),
        },
    )

    assert result.status == "comparable"
    assert result.allocated_exposure_amount == Decimal("250000.00")
    assert result.exposure_to_value_pct == Decimal("25.00")
    assert result.collateral_coverage_multiple == Decimal("4.00")


def test_reports_missing_valuation_without_estimating():
    result = calculate_credit_linkage(
        valuation_amount=None,
        valuation_currency=None,
        allocated_exposure_by_currency={
            "AED": Decimal("400000.00"),
        },
    )

    assert result.status == "missing_valuation"
    assert result.exposure_to_value_pct is None
    assert result.collateral_coverage_multiple is None


def test_reports_missing_allocated_exposure():
    result = calculate_credit_linkage(
        valuation_amount=Decimal("1000000.00"),
        valuation_currency="AED",
        allocated_exposure_by_currency={},
    )

    assert result.status == "no_allocated_exposure"
    assert result.exposure_to_value_pct is None
    assert result.collateral_coverage_multiple is None


def test_zero_valuation_does_not_divide_by_zero():
    result = calculate_credit_linkage(
        valuation_amount=Decimal("0.00"),
        valuation_currency="AED",
        allocated_exposure_by_currency={
            "AED": Decimal("100000.00"),
        },
    )

    assert result.status == "zero_valuation"
    assert result.exposure_to_value_pct is None
    assert result.collateral_coverage_multiple is None
