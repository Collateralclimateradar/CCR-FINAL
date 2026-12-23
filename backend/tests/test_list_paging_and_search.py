"""Totals, search and data-quality limits on list and create endpoints."""

from datetime import date, timedelta

from tests.support import org_url


def test_collateral_list_reports_total_and_searches(api_env):
    org = api_env.bank()
    headers = api_env.headers(org)
    api_env.collateral(org, external_ref="AA-1", city="Al Ain")
    api_env.collateral(org, external_ref="BB-2", owner_reference="aa-owner")
    api_env.collateral(org, external_ref="CC%3")
    api_env.collateral(org, external_ref="AA-9", is_archived=True)

    page = api_env.client.get(org_url(org, "/collaterals?limit=1"), headers=headers)
    assert (len(page.json()), page.headers["x-total-count"]) == (1, "3")

    found = api_env.client.get(org_url(org, "/collaterals?q=aa"), headers=headers)
    assert [c["external_ref"] for c in found.json()] == ["AA-1", "BB-2"]
    # Wildcards in the search text are matched literally.
    found = api_env.client.get(org_url(org, "/collaterals?q=%25"), headers=headers)
    assert [c["external_ref"] for c in found.json()] == ["CC%3"]


def test_audit_list_reports_total_and_actor(api_env):
    org = api_env.bank()
    headers = api_env.headers(org)
    for ref in ("A", "B"):
        api_env.client.post(
            org_url(org, "/collaterals"), headers=headers,
            json={"external_ref": ref, "property_type": "villa", "is_synthetic": True},
        )
    response = api_env.client.get(org_url(org, "/audit-logs?limit=1"), headers=headers)
    assert response.headers["x-total-count"] == "2"
    assert response.json()[0]["actor_name"] == "Test admin"


def test_audit_list_filters_by_date(api_env):
    org = api_env.bank()
    headers = api_env.headers(org)
    api_env.client.post(
        org_url(org, "/collaterals"), headers=headers,
        json={"external_ref": "A", "property_type": "villa", "is_synthetic": True},
    )
    url = org_url(org, "/audit-logs")
    past = api_env.client.get(url, params={"created_to": "2020-01-01T00:00:00Z"}, headers=headers)
    recent = api_env.client.get(url, params={"created_from": "2020-01-01T00:00:00Z"}, headers=headers)
    assert (len(past.json()), len(recent.json())) == (0, 1)


def test_future_valuation_date_is_rejected(api_env):
    org = api_env.bank()
    url = org_url(org, f"/collaterals/{api_env.collateral(org)}/valuations")
    headers = api_env.headers(org)
    body = {"value_amount": "100.00", "currency": "AED", "is_synthetic": True}
    future = (date.today() + timedelta(days=3)).isoformat()
    assert api_env.client.post(url, headers=headers, json={**body, "valuation_date": future}).status_code == 422
    assert api_env.client.post(url, headers=headers, json={**body, "valuation_date": "2025-01-01"}).status_code == 201


def test_oversized_description_is_rejected(api_env):
    org = api_env.bank()
    response = api_env.client.post(
        org_url(org, "/collaterals"), headers=api_env.headers(org),
        json={"external_ref": "A", "property_type": "villa", "is_synthetic": True,
              "description": "x" * 5001},
    )
    assert response.status_code == 422
