"""Find the fewest loans to review that hold a chosen part of the uncovered amount.

Exact arithmetic on a saved Mizan test. No model takes part in it.
"""

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_DOWN, Context, Decimal, localcontext

from ccr.models import MizanTest
from ccr.services.mizan_engine import FILS, HUNDRED, ZERO

GOAL_KINDS = ("reduce_pct", "reduce_amount", "remaining_at_most", "loan_count")
_CONTEXT = Context(prec=60)


class CoveragePlanError(ValueError):
    """The goal cannot be planned. The message is shown to the user."""


@dataclass
class UncoveredLoan:
    key: str
    # The bank's loan reference, or None when the file has none.
    loan_reference: str | None
    amount: Decimal = ZERO
    # The whole loan, and all the property that secures it after the shock.
    loan_balance: Decimal = ZERO
    value_after: Decimal = ZERO
    properties: list[str] = field(default_factory=list)
    property_types: list[str] = field(default_factory=list)
    emirates: list[str] = field(default_factory=list)
    # The highest rate on the property of this loan.
    shock_pct: Decimal = ZERO


def uncovered_loans(test: MizanTest) -> list[UncoveredLoan]:
    """Loans that the test leaves uncovered, the largest amount first."""

    loans: dict[str, UncoveredLoan] = {}
    for item in test.items:
        if not item["result"]:
            continue
        name = item["loan_reference"]
        key = f"loan:{name}" if name else f"row:{item['row_number']}"
        loan = loans.setdefault(key, UncoveredLoan(key, name or None))
        loan.amount += Decimal(item["result"]["uncovered_after"])
        loan.loan_balance = Decimal(item["loan_balance"])
        loan.value_after += Decimal(item["result"]["value_after"])
        loan.shock_pct = max(loan.shock_pct, Decimal(item["shock_pct"]))
        loan.properties.append(item["reference"])
        for values, value in (
            (loan.property_types, item["property_type"]),
            (loan.emirates, item["emirate"]),
        ):
            if value and value not in values:
                values.append(value)
    return sorted(
        (loan for loan in loans.values() if loan.amount > 0),
        key=lambda loan: (-loan.amount, loan.key),
    )


def _property_value(loan: UncoveredLoan) -> Decimal | None:
    """Value today of more property that still covers the gap after the shock."""

    left = HUNDRED - loan.shock_pct
    if left <= 0:
        return None
    return (loan.amount * HUNDRED / left).quantize(FILS, rounding=ROUND_CEILING)


def _pct(part: Decimal, whole: Decimal) -> Decimal:
    # Rounded down, so that a plan never claims more than it does.
    return (part * HUNDRED / whole).quantize(FILS, rounding=ROUND_DOWN)


def make_plan(
    test: MizanTest,
    *,
    kind: str,
    value: Decimal,
    emirates: list[str],
    property_types: list[str],
) -> dict:
    """Return the plan. Amounts are Decimals."""

    loans = [
        loan for loan in uncovered_loans(test)
        if (not emirates or set(emirates) & set(loan.emirates))
        and (not property_types or set(property_types) & set(loan.property_types))
    ]
    if not loans:
        raise CoveragePlanError("Every loan in this selection is covered.")

    with localcontext(_CONTEXT):
        total = sum((loan.amount for loan in loans), ZERO)
        count = None
        if kind == "loan_count":
            needed, count = None, min(int(value), len(loans))
        elif kind == "reduce_pct":
            needed = total * value / HUNDRED
        elif kind == "reduce_amount":
            needed = value
        else:
            needed = total - value
        if needed is not None:
            if needed <= 0:
                raise CoveragePlanError("The goal is already reached.")
            if needed > total:
                raise CoveragePlanError(
                    "The goal is larger than the uncovered amount."
                )

        lines, covered = [], ZERO
        for rank, loan in enumerate(loans, start=1):
            # The largest first: no smaller number of loans reaches the goal.
            if (rank > count) if count is not None else (covered >= needed):
                break
            covered += loan.amount
            lines.append({
                "rank": rank, "loan_reference": loan.loan_reference,
                "properties": loan.properties,
                "property_types": loan.property_types,
                "emirates": loan.emirates, "amount": loan.amount,
                "shock_pct": loan.shock_pct,
                "property_value": _property_value(loan),
                "covered_so_far": covered,
                "covered_so_far_pct": _pct(covered, total),
            })
        return {
            "uncovered_before": total,
            "covered": covered,
            "covered_pct": _pct(covered, total),
            "uncovered_after": total - covered,
            "loan_count": len(lines),
            "uncovered_loan_count": len(loans),
            "loans": lines,
        }


def standard_memo(plan: dict, *, test_name: str, is_demo: bool, language: str) -> str:
    """A complete memo without any model. The user can edit it."""

    def money(value) -> str:
        return f"AED {Decimal(value):,.2f}"

    first = plan["loans"][:10]
    more = plan["loan_count"] - len(first)
    if language == "ar":
        lines = [
            "مذكرة إلى لجنة المخاطر: خطة التغطية",
            "",
            f"أظهر اختبار الضغط المناخي «{test_name}» مبلغًا غير مغطى قدره {money(plan['uncovered_before'])}. عدد القروض المعنية: {plan['uncovered_loan_count']}. هذا سيناريو افتراضي، ولا يقيس الاختبار احتمال وقوعه.",
            f"نقترح مراجعة أكبر القروض أولًا. عددها في الخطة: {plan['loan_count']}. تحمل {money(plan['covered'])} من المبلغ غير المغطى، أي {plan['covered_pct']}%. ويبقى خارج الخطة {money(plan['uncovered_after'])}.",
            "يعتمد الترتيب على حجم الفجوة فقط، ولا يقيس احتمال تعثر العميل.",
            "",
            "المبلغ الذي يسد الفجوة في هذا السيناريو، بحسب العقار الضامن:",
            *(f"- العقار {', '.join(line['properties'][:3])}: {money(line['amount'])}" for line in first),
            *([f"- قروض أخرى في الخطة: {more}"] if more > 0 else []),
            "",
            "الإجراءات الممكنة لكل قرض: إعادة تقييم العقار، أو التأكد من التأمين، أو مناقشة العميل عند التجديد، أو تكوين مخصص، أو قبول الخطر مع ذكر السبب، أو سداد جزء أو ضمان إضافي إذا سمح العقد. حالة التأمين والإجراء المختار في جدول الخطة.",
            "هذه المبالغ ليست مطالبة للعملاء. يراجع البنك العقد والقيمة الفعلية للعقار قبل أي تواصل.",
            "تستند الأرقام إلى نسب الانخفاض المستخدمة في الاختبار، وليست توقعًا ولا تقييمًا عقاريًا.",
        ]
        if is_demo:
            lines.insert(1, "بيانات أو نسب تجريبية. لا تُستخدم لاتخاذ قرار.")
    else:
        lines = [
            "Memo to the risk committee: coverage plan",
            "",
            f"The climate stress test “{test_name}” shows an uncovered amount of {money(plan['uncovered_before'])}. Loans concerned: {plan['uncovered_loan_count']}. This is a hypothetical scenario. The test does not measure how likely it is.",
            f"We propose to review the largest loans first. Loans in the plan: {plan['loan_count']}. They hold {money(plan['covered'])} of the uncovered amount, or {plan['covered_pct']}%. Outside the plan: {money(plan['uncovered_after'])}.",
            "The order depends only on the size of the gap. It does not measure how likely a customer is to default.",
            "",
            "Amount that would close the gap in this scenario, by the property that secures the loan:",
            *(f"- {', '.join(line['properties'][:3])}: {money(line['amount'])}" for line in first),
            *([f"- Other loans in the plan: {more}"] if more > 0 else []),
            "",
            "Possible actions for each loan: value the property again, check the insurance, talk to the customer at renewal, set aside a provision, accept the risk and say why, or part repayment or more collateral if the contract allows it. The insurance and the chosen action are in the table of the plan.",
            "These amounts are not a demand on customers. The bank checks the contract and the actual value of the property before it contacts anyone.",
            "The figures depend on the rates used in the test. They are not a forecast or a valuation.",
        ]
        if is_demo:
            lines.insert(1, "Demo data or demo rates. Not for decisions.")
    return "\n".join(lines)
