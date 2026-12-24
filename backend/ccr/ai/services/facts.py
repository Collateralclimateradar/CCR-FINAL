"""Refuse a text of the model that has a number CCR did not give it."""

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")


class UnsupportedTextError(ValueError):
    """The answer of the model cannot be shown."""


def plain(value):
    """Decimals as text, so that no number loses a digit."""

    return f"{value:f}" if isinstance(value, Decimal) else value


def numbers_in(text: str) -> set[Decimal]:
    found = set()
    for match in re.findall(r"\d[\d.,]*", text.translate(_DIGITS)):
        try:
            found.add(Decimal(match.rstrip(".,").replace(",", "")))
        except InvalidOperation as exc:
            raise UnsupportedTextError("A number is not readable.") from exc
    return found


def known_numbers(facts) -> set[Decimal]:
    if isinstance(facts, dict):
        return set().union(*(known_numbers(v) for v in facts.values()), set())
    if isinstance(facts, (list, tuple)):
        return set().union(*(known_numbers(v) for v in facts), set())
    if isinstance(facts, bool) or facts is None:
        return set()
    if isinstance(facts, int):
        return {Decimal(facts)}
    # Amounts are text. Other text, such as a reference, is not a number.
    return {Decimal(facts)} if re.fullmatch(r"\d+(\.\d+)?", facts) else set()


def require_known_numbers(text: str, facts, names: Iterable[str] = ()) -> None:
    """names: references and other fixed text that may contain digits."""

    # The longest first, so that A-12 is not cut out of A-123.
    for name in sorted(filter(None, set(names)), key=len, reverse=True):
        text = text.replace(name, " ")
    if unknown := numbers_in(text) - known_numbers(facts):
        raise UnsupportedTextError(f"Unknown numbers: {len(unknown)}")
