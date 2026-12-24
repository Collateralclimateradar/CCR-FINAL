"""Mizan: what a climate shock does to the cover of a bank's loans.

Pure arithmetic on values the bank supplied. It invents no rate and no value.
Amounts are Decimals, rounded once, to the fils. Totals are sums of the lines,
so they always add up. mizan_check.py repeats the work in another way.
"""

from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext

METHOD_VERSION = "mizan-1"

FILS = Decimal("0.01")
HUNDRED = Decimal("100")
ZERO = Decimal("0.00")
CASES = ("low", "central", "high")
_CONTEXT = Context(prec=60, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class PropertyInput:
    """One property that has everything the calculation needs."""

    row_number: int
    # Properties with the same key secure the same loan.
    loan_key: str
    # The full balance of the loan, not a share of it.
    loan_amount: Decimal
    value: Decimal
    # Fall in value in percent, for each available case.
    shocks: dict[str, Decimal]


@dataclass(frozen=True, slots=True)
class PropertyResult:
    row_number: int
    value_before: Decimal
    loss: Decimal
    value_after: Decimal
    # This property's part of the loan.
    loan_amount: Decimal
    uncovered_before: Decimal
    uncovered_after: Decimal
    # Of the whole loan, against every property that secures it.
    ltv_before: Decimal
    ltv_after: Decimal | None


def split_amount(amount: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Split an amount to the fils without losing or adding one."""

    total = sum(weights)
    if not amount or not total:
        return [ZERO for _ in weights]
    units = int(amount / FILS)
    exact = [units * weight / total for weight in weights]
    parts = [int(value) for value in exact]
    by_remainder = sorted(
        range(len(weights)), key=lambda i: (parts[i] - exact[i], i)
    )
    for index in by_remainder[: units - sum(parts)]:
        parts[index] += 1
    return [part * FILS for part in parts]


def percent(part: Decimal, whole: Decimal) -> Decimal | None:
    with localcontext(_CONTEXT):
        return (part * HUNDRED / whole).quantize(FILS) if whole else None


def calculate(
    properties: list[PropertyInput], case: str = "central"
) -> list[PropertyResult]:
    """Return one result per property, in the order given."""

    loans: dict[str, list[PropertyInput]] = defaultdict(list)
    for item in properties:
        loans[item.loan_key].append(item)

    results: dict[int, PropertyResult] = {}
    with localcontext(_CONTEXT):
        for members in loans.values():
            loan = members[0].loan_amount
            values = [item.value for item in members]
            losses = [
                (item.value * item.shocks[case] / HUNDRED).quantize(FILS)
                for item in members
            ]
            before = sum(values)
            after = before - sum(losses)
            shares = split_amount(loan, values)
            gaps_before = split_amount(max(loan - before, ZERO), shares)
            gaps_after = split_amount(max(loan - after, ZERO), shares)

            for index, item in enumerate(members):
                results[item.row_number] = PropertyResult(
                    row_number=item.row_number,
                    value_before=values[index],
                    loss=losses[index],
                    value_after=values[index] - losses[index],
                    loan_amount=shares[index],
                    uncovered_before=gaps_before[index],
                    uncovered_after=gaps_after[index],
                    ltv_before=percent(loan, before),
                    ltv_after=percent(loan, after),
                )
    return [results[item.row_number] for item in properties]


_SUMMED = (
    "value_before", "loss", "value_after", "loan_amount",
    "uncovered_before", "uncovered_after",
)


def add_up(results: list[PropertyResult]) -> dict:
    with localcontext(_CONTEXT):
        totals = {
            name: sum((getattr(r, name) for r in results), ZERO)
            for name in _SUMMED
        }
        return {
            "count": len(results),
            **totals,
            "loss_pct": percent(totals["loss"], totals["value_before"]),
            "ltv_before": percent(totals["loan_amount"], totals["value_before"]),
            "ltv_after": percent(totals["loan_amount"], totals["value_after"]),
            "additional_uncovered": (
                totals["uncovered_after"] - totals["uncovered_before"]
            ),
        }
