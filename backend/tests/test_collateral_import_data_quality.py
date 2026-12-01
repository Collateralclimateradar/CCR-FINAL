
"""Data-quality edge-case tests for collateral CSV validation."""

import pytest

from ccr.services.collateral_import import validate_collateral_csv


def csv_bytes(content: str) -> bytes:
    return content.encode("utf-8")


def test_coordinate_boundaries_are_accepted():
    content = csv_bytes(
        "external_ref,property_type,is_synthetic,latitude,longitude\n"
        "COL-BOUNDARY-001,villa,true,90,-180\n"
        "COL-BOUNDARY-002,apartment,false,-90,180\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.total_rows == 2
    assert result.preview.valid_rows == 2
    assert result.preview.invalid_rows == 0
    assert len(result.valid_records) == 2


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [
        ("90.000001", "55.000000"),
        ("-90.000001", "55.000000"),
        ("25.000000", "180.000001"),
        ("25.000000", "-180.000001"),
    ],
)
def test_coordinates_outside_geographic_range_are_rejected(
    latitude,
    longitude,
):
    content = csv_bytes(
        "external_ref,property_type,is_synthetic,latitude,longitude\n"
        f"COL-INVALID-001,villa,true,{latitude},{longitude}\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.invalid_rows == 1
    assert result.preview.valid_rows == 0
    assert result.valid_records == []


def test_coordinate_precision_over_six_decimal_places_is_rejected():
    content = csv_bytes(
        "external_ref,property_type,is_synthetic,latitude,longitude\n"
        "COL-PRECISION-001,villa,true,25.1234567,55.123456\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.invalid_rows == 1
    assert result.valid_records == []


@pytest.mark.parametrize(
    "country_code",
    ["ae", "UAE", "1A", "A"],
)
def test_invalid_country_code_format_is_rejected(country_code):
    content = csv_bytes(
        "external_ref,property_type,is_synthetic,country_code\n"
        f"COL-COUNTRY-001,villa,true,{country_code}\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.invalid_rows == 1
    assert result.valid_records == []


def test_valid_country_code_is_accepted():
    content = csv_bytes(
        "external_ref,property_type,is_synthetic,country_code\n"
        "COL-COUNTRY-002,villa,true,AE\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.valid_rows == 1
    assert result.valid_records[0]["country_code"] == "AE"


def test_unparseable_boolean_value_is_rejected():
    content = csv_bytes(
        "external_ref,property_type,is_synthetic\n"
        "COL-BOOLEAN-001,villa,maybe\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.invalid_rows == 1
    assert result.valid_records == []


def test_blank_required_fields_are_rejected():
    content = csv_bytes(
        "external_ref,property_type,is_synthetic\n"
        ",villa,true\n"
        "COL-BLANK-002,,true\n"
        "COL-BLANK-003,villa,\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.total_rows == 3
    assert result.preview.valid_rows == 0
    assert result.preview.invalid_rows == 3
    assert result.valid_records == []


def test_optional_text_fields_are_trimmed():
    content = csv_bytes(
        "external_ref,property_type,is_synthetic,city,region,description\n"
        "COL-TRIM-001,villa,true, Dubai , Dubai , Main property \n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.valid_rows == 1

    record = result.valid_records[0]

    assert record["city"] == "Dubai"
    assert record["region"] == "Dubai"
    assert record["description"] == "Main property"


def test_blank_optional_fields_become_none():
    content = csv_bytes(
        "external_ref,property_type,is_synthetic,city,region,description\n"
        "COL-OPTIONAL-001,villa,true,,,\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.valid_rows == 1

    record = result.valid_records[0]

    assert record["city"] is None
    assert record["region"] is None
    assert record["description"] is None


def test_duplicate_references_after_whitespace_normalization_are_rejected():
    content = csv_bytes(
        "external_ref,property_type,is_synthetic\n"
        "COL-DUP-001,villa,true\n"
        " COL-DUP-001 ,apartment,false\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.total_rows == 2
    assert result.preview.valid_rows == 0
    assert result.preview.invalid_rows == 2
    assert result.valid_records == []

    duplicate_issues = [
        issue
        for issue in result.preview.issues
        if issue.code == "DUPLICATE_EXTERNAL_REF"
    ]

    assert len(duplicate_issues) == 2


def test_headers_with_surrounding_whitespace_are_normalized():
    content = csv_bytes(
        " external_ref , property_type , is_synthetic \n"
        "COL-HEADER-001,villa,true\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.valid_rows == 1
    assert result.preview.invalid_rows == 0
    assert result.valid_records[0]["external_ref"] == "COL-HEADER-001"


def test_missing_coordinates_are_warning_not_error():
    content = csv_bytes(
        "external_ref,property_type,is_synthetic\n"
        "COL-NO-LOCATION-001,villa,true\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.total_rows == 1
    assert result.preview.valid_rows == 1
    assert result.preview.invalid_rows == 0
    assert len(result.valid_records) == 1

    row = result.preview.rows[0]

    assert row.is_valid is True
    assert len(row.issues) == 1
    assert row.issues[0].code == "MISSING_COORDINATES"
    assert row.issues[0].severity == "warning"
    assert row.issues[0].field == "latitude"


def test_missing_coordinates_warning_does_not_block_other_valid_rows():
    content = csv_bytes(
        "external_ref,property_type,is_synthetic,latitude,longitude\n"
        "COL-WITH-LOCATION,villa,true,25.2,55.3\n"
        "COL-WITHOUT-LOCATION,apartment,false,,\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.total_rows == 2
    assert result.preview.valid_rows == 2
    assert result.preview.invalid_rows == 0
    assert len(result.valid_records) == 2

    warning_rows = [
        row
        for row in result.preview.rows
        if any(
            issue.code == "MISSING_COORDINATES"
            for issue in row.issues
        )
    ]

    assert len(warning_rows) == 1
    assert warning_rows[0].external_ref == "COL-WITHOUT-LOCATION"
    assert warning_rows[0].is_valid is True


def test_missing_coordinates_warning_is_not_added_when_coordinates_exist():
    content = csv_bytes(
        "external_ref,property_type,is_synthetic,latitude,longitude\n"
        "COL-HAS-LOCATION,villa,true,25.2,55.3\n"
    )

    result = validate_collateral_csv(content)

    assert result.preview.valid_rows == 1
    assert result.preview.rows[0].issues == []
