
"""Tests for CCR climate risk scoring and assessment synchronization."""

from decimal import Decimal

import pytest

from ccr.services.climate_risk_scoring import (
    classify_risk,
)


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (0, "low"),
        (1, "low"),
        (24.99, "low"),
        (25, "moderate"),
        (49.99, "moderate"),
        (50, "high"),
        (74.99, "high"),
        (75, "very_high"),
        (100, "very_high"),
    ],
)
def test_classify_risk(score, expected):
    assert classify_risk(score) == expected


@pytest.mark.parametrize(
    "score",
    [-1, -0.01, 100.01, 101],
)
def test_rejects_out_of_range_scores(score):
    with pytest.raises(ValueError, match="between 0 and 100"):
        classify_risk(score)


@pytest.mark.parametrize(
    "score",
    ["invalid", "", None, "abc"],
)
def test_rejects_invalid_numeric_scores(score):
    with pytest.raises(ValueError, match="valid number"):
        classify_risk(score)


@pytest.mark.parametrize(
    "score",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_rejects_non_finite_scores(score):
    with pytest.raises(ValueError, match="finite"):
        classify_risk(score)
