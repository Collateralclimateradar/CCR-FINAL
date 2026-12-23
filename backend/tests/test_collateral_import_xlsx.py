"""Excel imports, coordinate plausibility and existing-record previews."""

import io
import zipfile

import pytest
from openpyxl import Workbook

from ccr.services.collateral_import import (
    CSVImportError,
    validate_collateral_csv,
    validate_collateral_upload,
)
from tests.support import org_url

HEADERS = [
    "external_ref", "property_type", "country_code",
    "region", "latitude", "longitude", "is_synthetic",
]


def workbook(*rows, headers=HEADERS):
    book = Workbook()
    book.active.append(headers)
    for row in rows:
        book.active.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def codes(result):
    return [issue.code for issue in result.preview.issues]


def test_excel_rows_use_the_same_validation_as_csv():
    result = validate_collateral_upload(
        "portfolio.XLSX",
        workbook(
            ["X-1", "villa", "AE", "Dubai", 25.2048, 55.2708, True],
            [1002, "office", "AE", "Dubai", 25, 55.27, False],
            [None] * 7,
            ["X-3", None, "AE", "Dubai", 25.2, 55.27, True],
        ),
    )

    assert result.preview.total_rows == 3
    assert [r["external_ref"] for r in result.valid_records] == ["X-1", "1002"]
    assert str(result.valid_records[0]["latitude"]) == "25.2048"
    assert result.valid_records[1]["is_synthetic"] is False
    assert [r.row_number for r in result.preview.rows] == [2, 3, 5]


def test_broken_excel_file_is_reported():
    with pytest.raises(CSVImportError, match="Excel"):
        validate_collateral_upload("portfolio.xlsx", b"not a workbook")


def test_excel_file_that_expands_too_much_is_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", b"0" * (101 * 1024 * 1024))

    with pytest.raises(CSVImportError, match="too large"):
        validate_collateral_upload("portfolio.xlsx", buffer.getvalue())


def test_excel_row_limit_is_enforced(monkeypatch):
    monkeypatch.setattr("ccr.services.collateral_import.MAX_CSV_ROWS", 2)
    with pytest.raises(CSVImportError, match="row limit"):
        validate_collateral_upload(
            "p.xlsx",
            workbook(*[
                [f"X-{i}", "villa", "AE", "Dubai", 25.2, 55.2, True]
                for i in range(3)
            ]),
        )


@pytest.mark.parametrize(
    ("latitude", "longitude", "expected"),
    [
        ("25.2048", "55.2708", []),
        ("55.2708", "25.2048", ["COORDINATES_POSSIBLY_SWAPPED"]),
        ("48.8566", "2.3522", ["COORDINATES_OUTSIDE_COUNTRY"]),
        ("0", "0", ["COORDINATES_OUTSIDE_COUNTRY"]),
    ],
)
def test_implausible_uae_coordinates_are_warned_about(latitude, longitude, expected):
    result = validate_collateral_csv(
        "external_ref,property_type,country_code,latitude,longitude,is_synthetic\n"
        f"A-1,villa,AE,{latitude},{longitude},true\n".encode()
    )
    assert codes(result) == expected
    # A warning informs the bank; it never discards the record.
    assert result.preview.valid_rows == 1


def test_foreign_collateral_is_not_compared_with_the_uae():
    result = validate_collateral_csv(
        b"external_ref,property_type,country_code,latitude,longitude,is_synthetic\n"
        b"A-1,villa,FR,48.8566,2.3522,true\n"
    )
    assert codes(result) == []


def test_invalid_field_message_says_what_is_wrong():
    result = validate_collateral_csv(
        b"external_ref,property_type,latitude,longitude,is_synthetic\n"
        b"A-1,villa,25.1234567,55.2,true\n"
    )
    assert "6 decimal places" in result.preview.issues[0].message


def upload(env, org, headers, path, name, content):
    return env.client.post(
        org_url(org, f"/collaterals/{path}"),
        files={"file": (name, content, "application/octet-stream")},
        headers=headers,
    )


def test_excel_import_api_saves_records(api_env):
    org = api_env.bank()
    headers = api_env.headers(org)
    content = workbook(["X-1", "villa", "AE", "Dubai", 25.2, 55.27, True])

    response = upload(api_env, org, headers, "import", "p.xlsx", content)

    assert response.status_code == 200, response.text
    assert response.json()["imported_rows"] == 1
    listed = api_env.client.get(org_url(org, "/collaterals"), headers=headers)
    assert [c["external_ref"] for c in listed.json()] == ["X-1"]


def test_preview_flags_references_that_already_exist(api_env):
    org = api_env.bank()
    api_env.collateral(org, external_ref="X-1")
    other = api_env.bank()
    api_env.collateral(other, external_ref="X-2")
    content = workbook(
        ["X-1", "villa", "AE", "Dubai", 25.2, 55.27, True],
        ["X-2", "villa", "AE", "Dubai", 25.2, 55.27, True],
    )

    body = upload(
        api_env, org, api_env.headers(org), "import/preview", "p.xlsx", content
    ).json()

    assert (body["valid_rows"], body["invalid_rows"]) == (1, 1)
    assert [i["code"] for i in body["issues"]] == ["EXTERNAL_REF_ALREADY_EXISTS"]


def test_unsupported_file_type_is_rejected(api_env):
    org = api_env.bank()
    response = upload(
        api_env, org, api_env.headers(org), "import/preview", "p.pdf", b"%PDF"
    )
    assert response.status_code == 422
