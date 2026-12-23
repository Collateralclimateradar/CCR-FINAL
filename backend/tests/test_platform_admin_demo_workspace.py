"""Platform administrators try the bank tools in their own organization.

They may only touch synthetic records, and never another organization's.
"""

import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ccr.models import Collateral, Loan, LoanCollateral, Valuation
from tests.support import org_url
from tests.test_loans_api import loan_payload

DEMO_ONLY = "Platform administrators can work with synthetic demo data only."
VALUATION = {
    "value_amount": "900000.00", "currency": "AED",
    "valuation_date": "2026-01-01", "is_synthetic": True,
}
HEADER = (
    "external_ref,property_type,country_code,region,city,"
    "latitude,longitude,is_synthetic\n"
)


@pytest.fixture
def workspace(api_env):
    org = api_env.bank("CCR Platform")
    return org, api_env.headers(org, "platform_admin")


def csv(*flags):
    rows = [
        f"COL-{index},villa,AE,Dubai,Dubai,25.2,55.27,{flag}\n"
        for index, flag in enumerate(flags)
    ]
    return {"file": ("bank.csv", (HEADER + "".join(rows)).encode(), "text/csv")}


def count(api_env, model):
    with Session(api_env.engine) as db:
        return db.scalar(select(func.count()).select_from(model))


def refused(response):
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == DEMO_ONLY


def test_a_demo_file_is_analyzed_and_imported(api_env, workspace):
    org, headers = workspace
    url = org_url(org, "/collaterals/import")
    post = api_env.client.post

    analysis = post(f"{url}/analyze", files=csv("true"), headers=headers)
    assert analysis.status_code == 200, analysis.text
    assert post(f"{url}/preview", files=csv("true"), headers=headers).status_code == 200
    report = post(
        url, files=csv("true"), headers=headers,
        data={"mapping": json.dumps(analysis.json()["mapping"])},
    )
    assert report.status_code == 200, report.text
    assert report.json()["imported_rows"] == 1


def test_a_file_with_any_real_record_is_refused_whole(api_env, workspace):
    org, headers = workspace
    url = org_url(org, "/collaterals/import")
    refused(api_env.client.post(url, files=csv("true", "false"), headers=headers))
    assert count(api_env, Collateral) == 0


def test_a_file_declared_as_real_is_refused(api_env, workspace):
    org, headers = workspace
    url = org_url(org, "/collaterals/import")
    file = {"file": ("bank.csv", b"external_ref,property_type,region,latitude,longitude\nA,villa,Dubai,25.2,55.27\n")}
    mapping = api_env.client.post(
        f"{url}/analyze", files=file, headers=headers
    ).json()["mapping"]
    # Every required choice is made. Only the declaration is wrong.
    mapping["is_synthetic"] = False
    response = api_env.client.post(
        url, files=file, headers=headers, data={"mapping": json.dumps(mapping)}
    )
    refused(response)
    assert count(api_env, Collateral) == 0


def test_demo_records_can_be_managed(api_env, workspace):
    org, headers = workspace
    client = api_env.client
    collateral = org_url(org, f"/collaterals/{api_env.collateral(org)}")

    edited = client.patch(collateral, json={"city": "Deira"}, headers=headers)
    assert edited.status_code == 200, edited.text
    valued = client.post(f"{collateral}/valuations", json=VALUATION, headers=headers)
    assert valued.status_code == 201, valued.text
    assert client.delete(collateral, headers=headers).status_code == 200
    assert client.post(f"{collateral}/restore", headers=headers).status_code == 200


def test_demo_loans_can_be_managed_and_linked(api_env, workspace):
    org, headers = workspace
    client = api_env.client
    created = client.post(org_url(org, "/loans"), json=loan_payload(), headers=headers)
    assert created.status_code == 201, created.text
    loan = org_url(org, f"/loans/{created.json()['id']}")
    assert client.patch(
        loan, json={"borrower_reference": "X"}, headers=headers
    ).status_code == 200

    linked = client.post(
        f"{loan}/collateral-allocations", headers=headers,
        json={
            "collateral_id": str(api_env.collateral(org)),
            "allocated_exposure_amount": "1000.00",
        },
    )
    assert linked.status_code == 201, linked.text
    allocation = f"{loan}/collateral-allocations/{linked.json()['id']}"
    assert client.patch(
        allocation, json={"allocated_exposure_amount": "2000.00"}, headers=headers
    ).status_code == 200
    assert client.delete(allocation, headers=headers).status_code == 204


def test_real_collateral_is_never_changed(api_env, workspace):
    org, headers = workspace
    client = api_env.client
    real = org_url(org, f"/collaterals/{api_env.collateral(org, is_synthetic=False)}")
    demo = org_url(org, f"/collaterals/{api_env.collateral(org)}")
    archived = api_env.collateral(org, is_synthetic=False, is_archived=True)

    # Relabelling a real record as demo must not open it either.
    for change in ({"city": "Deira"}, {"is_synthetic": True}):
        refused(client.patch(real, json=change, headers=headers))
    refused(client.patch(demo, json={"is_synthetic": False}, headers=headers))
    refused(client.delete(real, headers=headers))
    refused(client.post(
        org_url(org, f"/collaterals/{archived}/restore"), headers=headers
    ))
    refused(client.post(f"{real}/valuations", json=VALUATION, headers=headers))
    refused(client.post(
        f"{demo}/valuations", json={**VALUATION, "is_synthetic": False},
        headers=headers,
    ))
    assert count(api_env, Valuation) == 0


def test_real_loans_are_never_changed(api_env, workspace):
    org, headers = workspace
    client = api_env.client
    refused(client.post(
        org_url(org, "/loans"), json=loan_payload(is_synthetic=False), headers=headers
    ))
    assert count(api_env, Loan) == 0

    loan_id = api_env.loan(org, is_synthetic=False)
    collateral_id = api_env.collateral(org, is_synthetic=False)
    loan = org_url(org, f"/loans/{loan_id}")
    refused(client.patch(loan, json={"borrower_reference": "X"}, headers=headers))
    refused(client.post(
        f"{loan}/collateral-allocations", headers=headers,
        json={"collateral_id": str(collateral_id), "allocated_exposure_amount": "1.00"},
    ))
    allocation = (
        f"{loan}/collateral-allocations/"
        f"{api_env.allocation(org, loan_id, collateral_id, '5.00')}"
    )
    refused(client.patch(
        allocation, json={"allocated_exposure_amount": "2.00"}, headers=headers
    ))
    refused(client.delete(allocation, headers=headers))
    assert count(api_env, LoanCollateral) == 1


def test_a_bank_still_works_with_real_records(api_env):
    org = api_env.bank()
    headers = api_env.headers(org, "analyst")
    response = api_env.client.post(
        org_url(org, "/collaterals/import"), files=csv("false"), headers=headers
    )
    assert response.json()["imported_rows"] == 1


def test_another_organization_stays_out_of_reach(api_env, workspace):
    _, headers = workspace
    bank = api_env.bank()
    collateral = api_env.collateral(bank)
    client = api_env.client
    for response in (
        client.post(org_url(bank, "/collaterals/import"), files=csv("true"), headers=headers),
        client.patch(org_url(bank, f"/collaterals/{collateral}"), json={"city": "X"}, headers=headers),
        client.delete(org_url(bank, f"/collaterals/{collateral}"), headers=headers),
        client.post(org_url(bank, "/loans"), json=loan_payload(), headers=headers),
    ):
        assert response.status_code == 404, response.text
