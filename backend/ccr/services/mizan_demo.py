"""Demo files for Mizan. The properties and the rates are made up.

Only one rate is published: 33 percent for a villa in storm surge zone 3
(Central Bank of the UAE, Financial Stability Report 2025).
"""

import io
from decimal import Decimal

from openpyxl import Workbook

_VILLA = {
    "storm_surge": (6, 18, 33, 46, 60),
    "rainfall_flood": (3, 8, 15, 23, 32),
}
# How much of the villa's rate each type has, in percent.
_SHARE = {
    "villa": 100, "apartment": 40, "hotel": 60, "under_construction": 80,
    "commercial": 65, "warehouse": 110, "leisure": 75,
}


def demo_rate_rows() -> list[list]:
    rows = [["hazard", "zone", "property_type", "shock_pct", "low_pct", "high_pct"]]
    for hazard, rates in _VILLA.items():
        for kind, share in _SHARE.items():
            for zone, rate in enumerate(rates, start=1):
                central = Decimal(rate * share) / 100
                rows.append([
                    hazard, zone, kind, central,
                    central * Decimal("0.7"), min(central * Decimal("1.3"), Decimal(100)),
                ])
    return rows


_HEADER = [
    "property_reference", "property_type", "emirate", "latitude", "longitude",
    "property_value", "valuation_date", "loan_amount", "loan_reference",
    "currency", "storm_surge_zone", "rainfall_flood_zone",
]

_PLACES = {
    "Dubai": (25.2048, 55.2708), "Abu Dhabi": (24.4539, 54.3773),
    "Sharjah": (25.3373, 55.4121), "Ajman": (25.4052, 55.5136),
    "Umm Al Quwain": (25.5205, 55.7134), "Ras Al Khaimah": (25.7895, 55.9432),
    "Fujairah": (25.1288, 56.3265),
}

# type, emirate, value, valuation date, loan, loan reference, surge, rain
_PROPERTIES = [
    ("villa", "Dubai", 3_000_000, "2026-09-10", 2_400_000, "LN-01", 3, 2),
    ("villa", "Dubai", 12_500_000, "2026-06-02", 7_000_000, "LN-02", 5, 1),
    ("villa", "Abu Dhabi", 4_250_000, "2026-08-21", 3_600_000, "LN-03", 4, 2),
    ("villa", "Ras Al Khaimah", 1_900_000, "2026-05-15", 1_500_000, "LN-04", 2, 4),
    ("villa", "Fujairah", 1_350_000, "2026-07-30", 1_100_000, "LN-05", 1, 5),
    ("apartment", "Dubai", 1_250_000, "2026-10-01", 980_000, "LN-06", 3, 3),
    ("apartment", "Sharjah", 640_000, "2026-04-18", 560_000, "LN-07", 1, 4),
    ("apartment", "Ajman", 410_000, "2026-03-09", 385_000, "LN-08", 2, 3),
    ("apartment", "Abu Dhabi", 2_100_000.75, "2026-11-12", 1_450_000.25, "LN-09", 4, 1),
    ("hotel", "Dubai", 85_000_000, "2026-02-20", 62_000_000, "LN-10", 5, 2),
    ("hotel", "Fujairah", 38_000_000, "2026-06-11", 27_500_000, "LN-11", 4, 4),
    ("hotel", "Ras Al Khaimah", 54_000_000, "2024-01-15", 41_000_000, "LN-12", 3, 3),
    ("office", "Dubai", 22_000_000, "2026-08-05", 18_700_000, "LN-13", 2, 3),
    ("office", "Abu Dhabi", 31_400_000, "2026-09-19", 20_000_000, "LN-14", 3, 1),
    ("retail", "Sharjah", 9_800_000, "2026-05-27", 8_900_000, "LN-15", 1, 5),
    ("retail", "Umm Al Quwain", 2_700_000, "2026-07-08", 2_300_000, "LN-16", 4, 2),
    ("warehouse", "Dubai", 7_600_000, "2026-10-14", 5_900_000, "LN-17", 2, 5),
    ("warehouse", "Abu Dhabi", 11_200_000, "2026-04-03", 9_100_000, "LN-18", 5, 3),
    ("warehouse", "Ajman", 3_300_000, "2026-08-28", 2_050_000, "LN-19", 1, 2),
    ("under construction", "Dubai", 46_000_000, "2026-11-02", 35_000_000, "LN-20", 3, 2),
    ("under construction", "Abu Dhabi", 28_000_000, "2026-09-25", 24_500_000, "LN-21", 2, 1),
    ("leisure", "Umm Al Quwain", 14_500_000, "2026-06-30", 9_900_000, "LN-22", 5, 4),
    # One loan on two properties: its balance is written on both rows.
    ("villa", "Dubai", 5_000_000, "2026-08-12", 6_200_000, "LN-23", 4, 2),
    ("apartment", "Dubai", 2_800_000, "2026-08-12", 6_200_000, "LN-23", 1, 1),
    # Already larger than the value before any shock.
    ("villa", "Sharjah", 1_700_000, "2026-01-22", 1_850_000, "LN-24", 1, 3),
    # Left out: no zone, and no value.
    ("villa", "Ajman", 1_450_000, "2026-05-05", 1_000_000, "LN-25", None, None),
    ("apartment", "Dubai", None, None, 720_000, "LN-26", 2, 2),
]


def demo_portfolio_rows() -> list[list]:
    rows = [_HEADER]
    for index, (kind, emirate, value, day, loan, reference, surge, rain) in enumerate(
        _PROPERTIES, start=1
    ):
        rows.append([
            f"DEMO-{index:03}", kind, emirate, *_PLACES[emirate], value, day,
            loan, reference, "AED", surge, rain,
        ])
    return rows


def workbook(rows: list[list], title: str) -> bytes:
    book = Workbook()
    book.active.title = title
    for row in rows:
        book.active.append(row)
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def demo_file(name: str) -> bytes:
    if name == "rates":
        return workbook(demo_rate_rows(), "Demo rates - not official")
    return workbook(demo_portfolio_rows(), "Demo collateral")
