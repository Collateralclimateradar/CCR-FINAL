"""An independent check of a Mizan result.

It shares no arithmetic with mizan_engine.py: whole fils and exact fractions
instead of Decimals. A result is only shown when both agree.
"""

from fractions import Fraction

from ccr.services.mizan_engine import PropertyInput, PropertyResult


class CalculationMismatchError(RuntimeError):
    """The two calculations disagree, so there is no result."""


def _fils(amount) -> int:
    value = Fraction(amount) * 100
    if value.denominator != 1:
        raise CalculationMismatchError("An amount is not in whole fils.")
    return value.numerator


def _half_up(value: Fraction) -> int:
    return (2 * value.numerator + value.denominator) // (2 * value.denominator)


def _require(condition: bool, what: str, row: int | None = None) -> None:
    if not condition:
        raise CalculationMismatchError(f"{what} (row {row})")


def _check_ratio(shown, loan: int, value: int, row: int | None) -> None:
    if value == 0:
        _require(shown is None, "loan to value", row)
    else:
        _require(
            shown is not None
            and _fils(shown) == _half_up(Fraction(loan * 10_000, value)),
            "loan to value", row,
        )


def check(
    properties: list[PropertyInput],
    results: list[PropertyResult],
    totals: dict,
    groupings: list[dict[str, dict]],
    case: str = "central",
) -> None:
    """Raise CalculationMismatchError unless every number is right."""

    _require(
        [p.row_number for p in properties] == [r.row_number for r in results],
        "rows",
    )

    loans: dict[str, list[tuple[PropertyInput, PropertyResult]]] = {}
    for item, result in zip(properties, results):
        loans.setdefault(item.loan_key, []).append((item, result))

    expected = dict.fromkeys(
        ("value_before", "loss", "value_after", "loan_amount",
         "uncovered_before", "uncovered_after"), 0,
    )
    for members in loans.values():
        amounts = {_fils(item.loan_amount) for item, _ in members}
        _require(len(amounts) == 1, "loan balance", members[0][0].row_number)
        loan = amounts.pop()
        value = sum(_fils(item.value) for item, _ in members)
        loss = 0
        for item, result in members:
            row = item.row_number
            own = _half_up(
                Fraction(_fils(item.value)) * Fraction(item.shocks[case]) / 100
            )
            loss += own
            _require(_fils(result.value_before) == _fils(item.value), "value", row)
            _require(_fils(result.loss) == own, "loss", row)
            _require(
                _fils(result.value_after) == _fils(item.value) - own,
                "value after", row,
            )
            # A share may differ from the exact one by less than a fils.
            exact = Fraction(loan * _fils(item.value), value)
            _require(abs(_fils(result.loan_amount) - exact) < 1, "share", row)

        gaps = {
            "uncovered_before": max(loan - value, 0),
            "uncovered_after": max(loan - value + loss, 0),
        }
        for name, gap in gaps.items():
            for item, result in members:
                part = _fils(getattr(result, name))
                exact = Fraction(gap * _fils(result.loan_amount), loan or 1)
                _require(abs(part - exact) < 1, name, item.row_number)
        for name, amount in {"loan_amount": loan, **gaps}.items():
            _require(
                sum(_fils(getattr(r, name)) for _, r in members) == amount,
                name, members[0][0].row_number,
            )
            expected[name] += amount
        expected["value_before"] += value
        expected["loss"] += loss
        expected["value_after"] += value - loss
        for item, result in members:
            _check_ratio(result.ltv_before, loan, value, item.row_number)
            _check_ratio(result.ltv_after, loan, value - loss, item.row_number)

    for name, amount in expected.items():
        _require(_fils(totals[name]) == amount, f"total {name}")
        for groups in groupings:
            _require(
                sum(_fils(group[name]) for group in groups.values()) == amount,
                f"groups {name}",
            )
    _require(
        _fils(totals["additional_uncovered"])
        == expected["uncovered_after"] - expected["uncovered_before"],
        "additional uncovered",
    )
    for groups in groupings:
        _require(
            sum(g["count"] for g in groups.values())
            == totals["count"] == len(properties),
            "count",
        )
    for line in (totals, *(g for groups in groupings for g in groups.values())):
        _check_ratio(
            line["loss_pct"], _fils(line["loss"]), _fils(line["value_before"]), None
        )
        _check_ratio(
            line["ltv_before"], _fils(line["loan_amount"]),
            _fils(line["value_before"]), None,
        )
        _check_ratio(
            line["ltv_after"], _fils(line["loan_amount"]),
            _fils(line["value_after"]), None,
        )
