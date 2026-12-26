"""Hidden control characters, for example from a copied cell, stop nothing."""

import io

import pytest
from openpyxl import load_workbook

from tests.support import org_url


def _body(**values):
    return {"external_ref": "COL-1", "property_type": "villa",
            "is_synthetic": False, **values}


def test_a_stored_hidden_character_does_not_stop_the_excel_export(api_env):
    bank = api_env.bank()
    api_env.collateral(bank, external_ref="COL\x02-1")
    response = api_env.client.get(
        org_url(bank, "/collateral-climate-exposure/export?format=xlsx"),
        headers=api_env.headers(bank),
    )
    assert response.status_code == 200
    sheet = load_workbook(io.BytesIO(response.content))["Collateral"]
    assert sheet["A2"].value == "COL-1"


@pytest.mark.parametrize("hidden", ["\x00", "\x02", "\x1f"])
def test_new_records_are_saved_without_hidden_characters(api_env, hidden):
    bank = api_env.bank()
    headers = api_env.headers(bank)
    collateral = api_env.client.post(
        org_url(bank, "/collaterals"), headers=headers,
        json=_body(external_ref=f"COL{hidden}-1", description=f"a{hidden}b\nc\td"),
    )
    assert collateral.status_code == 201, collateral.text
    assert collateral.json()["external_ref"] == "COL-1"
    assert collateral.json()["description"] == "ab\nc\td"
    changed = api_env.client.patch(
        org_url(bank, f"/collaterals/{collateral.json()['id']}"), headers=headers,
        json={"city": f"Du{hidden}bai"},
    )
    assert changed.json()["city"] == "Dubai"
    loan = api_env.client.post(org_url(bank, "/loans"), headers=headers, json={
        "external_ref": f"L{hidden}1", "original_amount": "10", "currency": "AED",
        "outstanding_balance": "5", "origination_date": "2025-01-01",
        "is_synthetic": False,
    })
    assert loan.json()["external_ref"] == "L1"


@pytest.mark.parametrize("path", ["import", "import/preview", "import/analyze"])
def test_files_are_read_without_hidden_characters(api_env, path):
    bank = api_env.bank()
    # Without the hidden character, both rows have the same reference.
    content = (b"external_ref,property_type,is_synthetic\n"
               b"C\x021,villa,false\nC1,villa,false\nC\x002,villa,false\n")
    response = api_env.client.post(
        org_url(bank, f"/collaterals/{path}"), headers=api_env.headers(bank),
        files={"file": ("a.csv", content)},
    )
    assert response.status_code == 200, response.text
    report = response.json().get("preview") or response.json()
    assert report.get("valid_rows", report.get("imported_rows")) == 1
    assert "DUPLICATE_EXTERNAL_REF" in {i["code"] for i in report["issues"]}
