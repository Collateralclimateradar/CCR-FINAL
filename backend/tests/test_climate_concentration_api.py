"""Concentration analysis and exposure report export."""

import csv
import io
from datetime import datetime, timezone
from decimal import Decimal

from openpyxl import load_workbook

from ccr.models import ClimateLocationHazardResult, ClimateLocationScreening
from tests.support import org_url

BASE = "/collateral-climate-exposure"


def screen(env, org, collateral, **levels):
    now = datetime.now(timezone.utc)
    location = {
        "latitude": Decimal("25.204800"),
        "longitude": Decimal("55.270800"),
        "retrieved_at": now,
    }
    screening = env.add(
        ClimateLocationScreening(
            organization_id=org, collateral_id=collateral,
            screened_at=now, is_synthetic=True, **location,
        )
    )
    for hazard, level in levels.items():
        env.add(
            ClimateLocationHazardResult(
                organization_id=org, collateral_id=collateral,
                screening_id=screening.id, hazard=hazard, level=level,
                source="test", assessment_scope="administrative_area",
                **location,
            )
        )


def portfolio(env):
    org = env.bank()
    dubai = env.collateral(org, external_ref="C-1", region="Dubai")
    dubai2 = env.collateral(org, external_ref="C-2", region=" dubai ")
    sharjah = env.collateral(
        org, external_ref="C-3", region="Sharjah", property_type="office"
    )
    env.collateral(org, external_ref="C-4", region=None)
    env.allocation(org, env.loan(org), dubai, "300.00")
    env.allocation(org, env.loan(org), sharjah, "100.00")
    env.allocation(org, env.loan(org, currency="USD"), dubai2, "50.00")
    screen(env, org, dubai, flood="high", coastal="low", extreme_heat="high")
    screen(env, org, sharjah, flood="low", coastal="low")
    return org


def test_concentration_groups_exposure_and_hazards_by_region(api_env):
    org = portfolio(api_env)
    response = api_env.client.get(
        org_url(org, f"{BASE}/concentration"), headers=api_env.headers(org, "viewer")
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["group_by"] == "region"
    groups = {group["name"]: group for group in body["groups"]}
    assert set(groups) == {"Dubai", "Sharjah", None}

    dubai = groups["Dubai"]
    assert dubai["collateral_count"] == 2
    assert dubai["elevated_collateral_count"] == 1
    assert dubai["allocated_exposure_by_currency"] == {"AED": "300.00", "USD": "50.00"}
    # Only collateral with a high or very high hazard counts as elevated.
    assert dubai["elevated_exposure_by_currency"] == {"AED": "300.00"}
    # Shares are computed inside each currency, never across them.
    assert dubai["exposure_share_pct_by_currency"] == {"AED": "75.00", "USD": "100.00"}
    assert dubai["hazard_levels"]["flood"] == {"high": 1, "not_screened": 1}

    # A hazard absent from a screening is reported as unknown, not as low.
    assert groups["Sharjah"]["hazard_levels"]["extreme_heat"] == {"not_screened": 1}
    assert groups[None]["allocated_exposure_by_currency"] == {}


def test_concentration_by_property_type(api_env):
    org = portfolio(api_env)
    body = api_env.client.get(
        org_url(org, f"{BASE}/concentration?group_by=property_type"),
        headers=api_env.headers(org),
    ).json()
    assert {g["name"]: g["collateral_count"] for g in body["groups"]} == {
        "villa": 3, "office": 1,
    }


def test_concentration_is_tenant_isolated(api_env):
    org = portfolio(api_env)
    other = api_env.bank()
    response = api_env.client.get(
        org_url(org, f"{BASE}/concentration"), headers=api_env.headers(other)
    )
    assert response.status_code == 404


def test_csv_export_is_complete_audited_and_formula_safe(api_env):
    org = portfolio(api_env)
    api_env.collateral(org, external_ref='=HYPERLINK("http://x")')
    headers = api_env.headers(org)

    response = api_env.client.get(
        org_url(org, f"{BASE}/export?format=csv"), headers=headers
    )

    assert response.status_code == 200, response.text
    assert "attachment" in response.headers["content-disposition"]
    rows = {
        row["external_reference"]: row
        for row in csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))
    }
    assert len(rows) == 5
    assert "'=HYPERLINK(\"http://x\")" in rows
    assert rows["C-1"]["allocated_exposure_AED"] == "300.00"
    assert rows["C-1"]["flood"] == "high"
    assert rows["C-3"]["extreme_heat"] == "not_screened"

    logs = api_env.client.get(
        org_url(org, "/audit-logs?action=exposure_report.exported"), headers=headers
    ).json()
    assert logs[0]["after_data"] == {"format": "csv", "collateral_count": 5}


def test_excel_export_keeps_text_as_text(api_env):
    org = portfolio(api_env)
    api_env.collateral(org, external_ref="=1+1")
    response = api_env.client.get(
        org_url(org, f"{BASE}/export?format=xlsx"), headers=api_env.headers(org)
    )
    assert response.status_code == 200, response.text
    book = load_workbook(io.BytesIO(response.content))
    cells = {cell.value: cell for cell in book["Collateral"]["A"]}
    assert cells["=1+1"].data_type == "s"
    assert "Notice" in book.sheetnames


def test_report_items_carry_coordinates_for_the_map(api_env):
    org = portfolio(api_env)
    body = api_env.client.get(org_url(org, BASE), headers=api_env.headers(org)).json()
    first = body["items"][0]
    assert (first["latitude"], first["longitude"]) == ("25.204800", "55.270800")


def test_single_collateral_report(api_env):
    org = portfolio(api_env)
    target = api_env.collateral(org, external_ref="ONE")
    api_env.allocation(org, api_env.loan(org, external_ref="L-1"), target, "10.00")
    archived = api_env.collateral(org, is_archived=True)
    headers = api_env.headers(org)

    response = api_env.client.get(org_url(org, f"{BASE}/{target}"), headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["external_reference"] == "ONE"
    assert [a["loan_reference"] for a in body["loan_allocations"]] == ["L-1"]

    foreign = api_env.collateral(api_env.bank())
    for missing in (archived, foreign):
        assert api_env.client.get(
            org_url(org, f"{BASE}/{missing}"), headers=headers
        ).status_code == 404
