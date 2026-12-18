
"""Currency-safe linkage between collateral valuation and allocated credit exposure.

This module intentionally performs arithmetic only when valuation and exposure
are available in the same currency. It does not estimate climate damage or
financial loss.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Mapping, Optional


CENT = Decimal("0.01")
HUNDRED = Decimal("100")


@dataclass(frozen=True)
class CreditLinkageResult:
    status: str
    currency: Optional[str]
    allocated_exposure_amount: Optional[Decimal]
    exposure_to_value_pct: Optional[Decimal]
    collateral_coverage_multiple: Optional[Decimal]


def _to_decimal(value: object) -> Optional[Decimal]:
    """Convert supported numeric values to Decimal without float arithmetic."""
    if value is None:
        return None

    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None

    if not result.is_finite():
        return None

    return result


def _empty_result(
    status: str,
    currency: Optional[str] = None,
    exposure: Optional[Decimal] = None,
) -> CreditLinkageResult:
    return CreditLinkageResult(
        status=status,
        currency=currency,
        allocated_exposure_amount=exposure,
        exposure_to_value_pct=None,
        collateral_coverage_multiple=None,
    )


def calculate_credit_linkage(
    valuation_amount: Optional[Decimal],
    valuation_currency: Optional[str],
    allocated_exposure_by_currency: Mapping[str, Decimal],
) -> CreditLinkageResult:
    """Calculate exposure-to-value and collateral coverage safely.

    Status values:
    - comparable
    - missing_valuation
    - no_allocated_exposure
    - currency_mismatch
    - zero_valuation
    - invalid_input
    """
    if not isinstance(allocated_exposure_by_currency, Mapping):
        return _empty_result("invalid_input")

    normalized_currency = (
        valuation_currency.strip().upper()
        if isinstance(valuation_currency, str) and valuation_currency.strip()
        else None
    )

    value = _to_decimal(valuation_amount)

    if value is not None and value < 0:
        return _empty_result("invalid_input", normalized_currency)

    normalized_exposures: dict[str, Decimal] = {}

    for currency, raw_amount in allocated_exposure_by_currency.items():
        if not isinstance(currency, str) or not currency.strip():
            return _empty_result("invalid_input", normalized_currency)

        amount = _to_decimal(raw_amount)
        if amount is None or amount < 0:
            return _empty_result("invalid_input", normalized_currency)

        code = currency.strip().upper()
        normalized_exposures[code] = (
            normalized_exposures.get(code, Decimal("0")) + amount
        )

    if not normalized_exposures:
        return _empty_result("no_allocated_exposure", normalized_currency)

    if value is None or normalized_currency is None:
        return _empty_result("missing_valuation", normalized_currency)

    matching_exposure = normalized_exposures.get(normalized_currency)

    if matching_exposure is None:
        return _empty_result("currency_mismatch", normalized_currency)

    if value == 0:
        return _empty_result(
            "zero_valuation",
            normalized_currency,
            matching_exposure,
        )

    exposure_to_value = (
        matching_exposure / value * HUNDRED
    ).quantize(CENT, rounding=ROUND_HALF_UP)

    coverage_multiple = (
        value / matching_exposure
    ).quantize(CENT, rounding=ROUND_HALF_UP) if matching_exposure else None

    return CreditLinkageResult(
        status="comparable",
        currency=normalized_currency,
        allocated_exposure_amount=matching_exposure,
        exposure_to_value_pct=exposure_to_value,
        collateral_coverage_multiple=coverage_multiple,
    )
