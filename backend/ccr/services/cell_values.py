"""Read the amounts, dates and zones that people write in bank files.

Nothing is guessed: what is unclear is None.
"""

import re
from collections.abc import Iterable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

ARABIC_NUMBERS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
FILS = Decimal("0.01")
MAX_AMOUNT = Decimal("1e15")


def decimal_of(text: str) -> Decimal | None:
    """Read 1,250,000.50 or ١٢٥٠٠٠٠٫٥. Anything unclear is None."""

    text = text.translate(ARABIC_NUMBERS).replace("٬", ",").strip()
    if not re.fullmatch(r"(\d{1,3}(,\d{3})+|\d+)(\.\d+)?", text):
        return None
    return Decimal(text.replace(",", ""))


def amount_of(text: str) -> Decimal | None:
    amount = decimal_of(text)
    if amount is None or amount >= MAX_AMOUNT:
        return None
    return amount.quantize(FILS, rounding=ROUND_HALF_UP)


def zone_of(text: str) -> int | None:
    # Not simplify(): it would drop the sign of -3.
    text = text.translate(ARABIC_NUMBERS).strip().lower()
    match = re.fullmatch(r"(?:zone|منطقة|المنطقة)?\s*([1-5])(?:\.0+)?", text)
    return int(match[1]) if match else None


def date_of(text: str) -> tuple[date | None, bool]:
    """Return the date, and whether day and month could be exchanged."""

    text = text.translate(ARABIC_NUMBERS).strip()
    try:
        if match := re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T]|$)", text):
            return date(*map(int, match.groups())), False
        if match := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", text):
            day, month, year = map(int, match.groups())
            return date(year, month, day), day <= 12 and day != month
    except ValueError:
        pass
    return None, False


def has_month_first(texts: Iterable[str]) -> bool:
    """12/25/2024 shows that 03/04/2024 in the same file is 4 March."""

    for text in texts:
        match = re.fullmatch(
            r"(\d{1,2})[/.-](\d{1,2})[/.-]\d{4}",
            text.translate(ARABIC_NUMBERS).strip(),
        )
        if match and int(match[1]) <= 12 < int(match[2]):
            return True
    return False


MONTH_FIRST = (
    "The dates in this file have the month first. Write them as "
    "year-month-day, for example 2024-12-25."
)
