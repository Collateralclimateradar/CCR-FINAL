
"""Tests for ThinkHazard result normalization."""

from datetime import datetime, timedelta, timezone

import pytest

from ccr.services.climate_data_provider import (
    ClimateDataValidationError,
    ClimateHazard,
    HazardLevel,
)
from ccr.services.thinkhazard_normalizer import (
    ThinkHazardNormalizationError,
    normalize_thinkhazard_results,
)


LATITUDE = 25.2048
LONGITUDE = 55.2708
DIVISION_CODE = "ARE002"


def make_payload():
    """Return representative ThinkHazard classifications."""
    return [
        {
            "hazardtype": {
                "mnemonic": "FL",
                "hazardtype": "River flood",
            },
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        },
        {
            "hazardtype": {
                "mnemonic": "UF",
                "hazardtype": "Urban flood",
            },
            "hazardlevel": {
                "mnemonic": "MED",
                "title": "Medium",
            },
        },
        {
            "hazardtype": {
                "mnemonic": "CF",
                "hazardtype": "Coastal flood",
            },
            "hazardlevel": {
                "mnemonic": "MED",
                "title": "Medium",
            },
        },
        {
            "hazardtype": {
                "mnemonic": "EH",
                "hazardtype": "Extreme heat",
            },
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        },
    ]


def normalize(payload=None, **overrides):
    """Call the normalizer with standard valid arguments."""
    arguments = {
        "division_code": DIVISION_CODE,
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
    }
    arguments.update(overrides)

    return normalize_thinkhazard_results(
        make_payload() if payload is None else payload,
        **arguments,
    )


def test_normalizes_all_supported_hazards():
    results = normalize()

    assert len(results) == 3
    assert {result.hazard for result in results} == {
        ClimateHazard.FLOOD,
        ClimateHazard.COASTAL,
        ClimateHazard.EXTREME_HEAT,
    }


def test_normalizes_hazard_levels():
    results = normalize()

    levels = {
        result.hazard: result.level
        for result in results
    }

    assert levels[ClimateHazard.FLOOD] == HazardLevel.HIGH
    assert levels[ClimateHazard.COASTAL] == HazardLevel.MODERATE
    assert levels[ClimateHazard.EXTREME_HEAT] == HazardLevel.HIGH


def test_combines_river_and_urban_flood_using_highest_level():
    results = normalize(hazards=(ClimateHazard.FLOOD,))

    assert len(results) == 1
    assert results[0].hazard == ClimateHazard.FLOOD
    assert results[0].level == HazardLevel.HIGH


def test_preserves_all_flood_mnemonics_when_higher_level_is_first():
    results = normalize(hazards=(ClimateHazard.FLOOD,))

    assert len(results) == 1
    assert results[0].reference_url == (
        "https://thinkhazard.org/en/report/ARE002/FL,UF"
    )


def test_preserves_all_flood_mnemonics_when_higher_level_is_last():
    payload = [
        {
            "hazardtype": {"mnemonic": "UF"},
            "hazardlevel": {
                "mnemonic": "MED",
                "title": "Medium",
            },
        },
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        },
    ]

    results = normalize(
        payload,
        hazards=(ClimateHazard.FLOOD,),
    )

    assert len(results) == 1
    assert results[0].level == HazardLevel.HIGH
    assert results[0].reference_url == (
        "https://thinkhazard.org/en/report/ARE002/UF,FL"
    )


def test_does_not_duplicate_repeated_hazard_mnemonics():
    payload = [
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {
                "mnemonic": "MED",
                "title": "Medium",
            },
        },
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        },
    ]

    results = normalize(
        payload,
        hazards=(ClimateHazard.FLOOD,),
    )

    assert len(results) == 1
    assert results[0].level == HazardLevel.HIGH
    assert results[0].reference_url == (
        "https://thinkhazard.org/en/report/ARE002/FL"
    )


def test_normalizes_very_high_level():
    payload = [
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {
                "mnemonic": "VHI",
                "title": "Very High",
            },
        }
    ]

    results = normalize(payload, hazards=(ClimateHazard.FLOOD,))

    assert len(results) == 1
    assert results[0].level == HazardLevel.VERY_HIGH
    assert results[0].raw_category == "Very High"


def test_very_high_level_takes_precedence_over_high():
    payload = [
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        },
        {
            "hazardtype": {"mnemonic": "UF"},
            "hazardlevel": {
                "mnemonic": "VHI",
                "title": "Very High",
            },
        },
    ]

    results = normalize(payload, hazards=(ClimateHazard.FLOOD,))

    assert len(results) == 1
    assert results[0].level == HazardLevel.VERY_HIGH
    assert results[0].raw_category == "Very High"
    assert results[0].reference_url == (
        "https://thinkhazard.org/en/report/ARE002/FL,UF"
    )


def test_filters_unrequested_hazards():
    results = normalize(hazards=(ClimateHazard.COASTAL,))

    assert len(results) == 1
    assert results[0].hazard == ClimateHazard.COASTAL


def test_preserves_source_and_coordinates():
    results = normalize()

    for result in results:
        assert result.source == "thinkhazard"
        assert result.latitude == LATITUDE
        assert result.longitude == LONGITUDE
        assert result.retrieved_at.tzinfo is not None


def test_preserves_reference_url():
    results = normalize(hazards=(ClimateHazard.FLOOD,))

    assert len(results) == 1
    assert results[0].reference_url == (
        "https://thinkhazard.org/en/report/ARE002/FL,UF"
    )


def test_sets_administrative_area_metadata():
    results = normalize(
        hazards=(ClimateHazard.FLOOD,),
        administrative_area="Ajman",
        administrative_level="admin1",
    )

    assert len(results) == 1

    result = results[0]
    assert result.assessment_scope == "administrative_area"
    assert result.administrative_area == "Ajman"
    assert result.administrative_level == "admin1"


def test_defaults_to_unspecified_scope_without_area_metadata():
    results = normalize(hazards=(ClimateHazard.FLOOD,))

    result = results[0]
    assert result.assessment_scope == "unspecified"
    assert result.administrative_area is None
    assert result.administrative_level is None


def test_accepts_explicit_retrieved_at():
    retrieved_at = datetime(
        2026, 1, 15, 10, 30, tzinfo=timezone.utc
    )

    results = normalize(
        hazards=(ClimateHazard.FLOOD,),
        retrieved_at=retrieved_at,
    )

    assert results[0].retrieved_at == retrieved_at


def test_preserves_very_low_raw_category():
    payload = [
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {
                "mnemonic": "VLO",
                "title": "Very Low",
            },
        }
    ]

    results = normalize(payload, hazards=(ClimateHazard.FLOOD,))

    assert len(results) == 1
    assert results[0].level == HazardLevel.LOW
    assert results[0].raw_category == "Very Low"


def test_uses_level_mnemonic_when_title_is_missing():
    payload = [
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {"mnemonic": "HIG"},
        }
    ]

    results = normalize(payload, hazards=(ClimateHazard.FLOOD,))

    assert results[0].raw_category == "HIG"


def test_ignores_unsupported_hazard_types():
    payload = [
        {
            "hazardtype": {"mnemonic": "OTHER"},
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        },
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        },
    ]

    results = normalize(
        payload,
        hazards=(ClimateHazard.FLOOD,),
    )

    assert len(results) == 1
    assert results[0].hazard == ClimateHazard.FLOOD
    assert results[0].level == HazardLevel.HIGH
    assert results[0].reference_url.endswith("/FL")


def test_returns_empty_list_when_no_hazards_are_requested():
    assert normalize([], hazards=()) == []


def test_returns_unknown_for_missing_requested_hazards():
    results = normalize([], hazards=(ClimateHazard.FLOOD,))

    assert len(results) == 1
    assert results[0].hazard == ClimateHazard.FLOOD
    assert results[0].level == HazardLevel.UNKNOWN
    assert results[0].raw_category == "Not reported by ThinkHazard"
    assert results[0].reference_url is None


@pytest.mark.parametrize(
    "division_code",
    [0, -1, True, "", "invalid-code", "are002", None, 1.5],
)
def test_rejects_invalid_division_codes(division_code):
    with pytest.raises(ThinkHazardNormalizationError):
        normalize(division_code=division_code)


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [
        (91, 0),
        (-91, 0),
        (0, 181),
        (0, -181),
        (float("nan"), 0),
        (0, float("inf")),
        (True, 0),
        ("invalid", 0),
    ],
)
def test_rejects_invalid_coordinates(latitude, longitude):
    with pytest.raises(ThinkHazardNormalizationError):
        normalize(latitude=latitude, longitude=longitude)


def test_rejects_non_list_payload():
    with pytest.raises(ThinkHazardNormalizationError, match="list"):
        normalize(payload={"hazards": []})


def test_rejects_non_object_hazard_entry():
    with pytest.raises(ThinkHazardNormalizationError, match="object"):
        normalize(payload=["invalid"])


@pytest.mark.parametrize(
    "hazard_type",
    [None, [], "flood", 123],
)
def test_rejects_invalid_hazard_type_object(hazard_type):
    payload = [
        {
            "hazardtype": hazard_type,
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        }
    ]

    with pytest.raises(ThinkHazardNormalizationError):
        normalize(payload)


@pytest.mark.parametrize(
    "hazard_level",
    [None, [], "high", 123],
)
def test_rejects_invalid_hazard_level_object(hazard_level):
    payload = [
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": hazard_level,
        }
    ]

    with pytest.raises(ThinkHazardNormalizationError):
        normalize(payload)


def test_rejects_missing_hazard_type():
    payload = [
        {
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            }
        }
    ]

    with pytest.raises(ThinkHazardNormalizationError):
        normalize(payload)


def test_rejects_missing_hazard_level_mnemonic():
    payload = [
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {"title": "High"},
        }
    ]

    with pytest.raises(ThinkHazardNormalizationError):
        normalize(payload)


@pytest.mark.parametrize(
    "mnemonic",
    [None, 123, []],
)
def test_rejects_invalid_hazard_mnemonic(mnemonic):
    payload = [
        {
            "hazardtype": {"mnemonic": mnemonic},
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        }
    ]

    with pytest.raises(ThinkHazardNormalizationError):
        normalize(payload)


def test_ignores_empty_hazard_mnemonic():
    payload = [
        {
            "hazardtype": {"mnemonic": ""},
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        }
    ]

    results = normalize(
        payload,
        hazards=(ClimateHazard.FLOOD,),
    )

    assert len(results) == 1
    assert results[0].hazard == ClimateHazard.FLOOD
    assert results[0].level == HazardLevel.UNKNOWN
    assert results[0].reference_url is None


@pytest.mark.parametrize(
    "mnemonic",
    [None, "", 123, []],
)
def test_rejects_invalid_hazard_level_mnemonic(mnemonic):
    payload = [
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {"mnemonic": mnemonic},
        }
    ]

    with pytest.raises(ThinkHazardNormalizationError):
        normalize(payload)


def test_rejects_unsupported_level_for_supported_hazard():
    payload = [
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {
                "mnemonic": "INVALID",
                "title": "Invalid",
            },
        }
    ]

    with pytest.raises(
        ThinkHazardNormalizationError,
        match="Unsupported ThinkHazard level",
    ):
        normalize(payload)


def test_rejects_invalid_retrieved_at_type():
    with pytest.raises(ThinkHazardNormalizationError):
        normalize(retrieved_at="not-a-datetime")


def test_rejects_naive_retrieved_at():
    naive_datetime = datetime(2026, 1, 15, 10, 30)

    with pytest.raises(ClimateDataValidationError):
        normalize(
            hazards=(ClimateHazard.FLOOD,),
            retrieved_at=naive_datetime,
        )


def test_rejects_future_retrieved_at():
    future_datetime = datetime.now(timezone.utc) + timedelta(days=1)

    with pytest.raises(ClimateDataValidationError):
        normalize(
            hazards=(ClimateHazard.FLOOD,),
            retrieved_at=future_datetime,
        )


def test_rejects_invalid_hazard_collection():
    with pytest.raises(ThinkHazardNormalizationError, match="hazards"):
        normalize(hazards=[ClimateHazard.FLOOD])


@pytest.mark.parametrize(
    "hazards",
    [
        "flood",
        [ClimateHazard.FLOOD],
        (ClimateHazard.FLOOD.value,),
        (None,),
    ],
)
def test_rejects_invalid_hazard_collection_types(hazards):
    with pytest.raises(ThinkHazardNormalizationError):
        normalize(hazards=hazards)


def test_requires_administrative_area_and_level_together():
    with pytest.raises(
        ThinkHazardNormalizationError,
        match="provided together",
    ):
        normalize(administrative_area="Ajman")


@pytest.mark.parametrize(
    ("administrative_area", "administrative_level"),
    [
        ("", "admin1"),
        ("   ", "admin1"),
        ("Ajman", ""),
        ("Ajman", "   "),
        (123, "admin1"),
        ("Ajman", 1),
    ],
)
def test_rejects_invalid_administrative_metadata(
    administrative_area,
    administrative_level,
):
    with pytest.raises(ThinkHazardNormalizationError):
        normalize(
            administrative_area=administrative_area,
            administrative_level=administrative_level,
        )


def test_accepts_legacy_positive_integer_division_code():
    results = normalize(
        division_code=12345,
        hazards=(ClimateHazard.FLOOD,),
    )

    assert len(results) == 1
    assert "/12345/" in results[0].reference_url


def test_preserves_first_seen_hazard_order():
    payload = [
        {
            "hazardtype": {"mnemonic": "EH"},
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        },
        {
            "hazardtype": {"mnemonic": "CF"},
            "hazardlevel": {
                "mnemonic": "MED",
                "title": "Medium",
            },
        },
        {
            "hazardtype": {"mnemonic": "FL"},
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        },
    ]

    results = normalize(payload)

    assert [result.hazard for result in results] == [
        ClimateHazard.EXTREME_HEAT,
        ClimateHazard.COASTAL,
        ClimateHazard.FLOOD,
    ]
