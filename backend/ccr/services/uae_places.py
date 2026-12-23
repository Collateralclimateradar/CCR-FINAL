"""Names of UAE places, as banks write them in English and Arabic."""

import re
import unicodedata

# The spelling CCR stores, and the spellings it recognizes.
PLACES = {
    "Abu Dhabi": ("abu dhabi", "abudhabi", "أبوظبي", "أبو ظبي"),
    "Dubai": ("dubai", "دبي"),
    "Sharjah": ("sharjah", "الشارقة"),
    "Ajman": ("ajman", "عجمان"),
    "Umm Al Quwain": ("umm al quwain", "umm al qaiwain", "أم القيوين"),
    "Ras Al Khaimah": ("ras al khaimah", "رأس الخيمة"),
    "Fujairah": ("fujairah", "al fujairah", "الفجيرة"),
    "Al Ain": ("al ain", "العين"),
}

# Places that are not emirates, and the emirate they belong to.
_EMIRATE_OF = {"Al Ain": "Abu Dhabi"}

_ARABIC_LETTERS = str.maketrans("أإآةى", "اااهي", "ـ")


def simplify(value: str) -> str:
    """One spelling for names that differ in case, marks or punctuation."""

    text = unicodedata.normalize("NFKC", value).casefold()
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.translate(_ARABIC_LETTERS)
    return " ".join(re.sub(r"[\W_]+", " ", text).split())


PLACE_BY_NAME = {
    simplify(name): place for place, names in PLACES.items() for name in names
}


def stated_emirate(region: str | None, country_code: str | None) -> str | None:
    """Return the emirate a record names, or None when it is not certain.

    Only exact names count. A guess here would become a hazard level.
    """

    # A record without a country is expected to be in CCR's market, the UAE.
    if not region or country_code not in (None, "AE"):
        return None

    place = PLACE_BY_NAME.get(simplify(region))
    return _EMIRATE_OF.get(place, place)
