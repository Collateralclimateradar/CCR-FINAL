"""Rules that keep loan-collateral relationships valid and not orphaned."""

import uuid

from ccr.models import Collateral, LoanCollateral
from sqlalchemy.orm import Session
from tests.support import org_url


def allocate(env, org, loan, collateral, headers, amount="100.00"):
    return env.client.post(
        org_url(org, f"/loans/{loan}/collateral-allocations"),
        json={
            "collateral_id": str(collateral),
            "allocated_exposure_amount": amount,
        },
        headers=headers,
    )


def test_collateral_securing_a_loan_cannot_be_archived(api_env):
    org = api_env.bank()
    headers = api_env.headers(org)
    collateral = api_env.collateral(org)
    allocation = api_env.allocation(org, api_env.loan(org), collateral, "10")
    url = org_url(org, f"/collaterals/{collateral}")

    blocked = api_env.client.delete(url, headers=headers)
    assert blocked.status_code == 409
    assert "loan" in blocked.json()["detail"].lower()

    with Session(api_env.engine) as db:
        assert db.get(Collateral, collateral).is_archived is False
        db.delete(db.get(LoanCollateral, allocation))
        db.commit()

    assert api_env.client.delete(url, headers=headers).status_code == 200


def test_synthetic_and_real_records_cannot_be_linked(api_env):
    org = api_env.bank()
    headers = api_env.headers(org)
    response = allocate(
        api_env,
        org,
        api_env.loan(org, is_synthetic=False),
        api_env.collateral(org, is_synthetic=True),
        headers,
    )
    assert response.status_code == 422
    assert "synthetic" in response.json()["detail"].lower()


def test_linked_collateral_cannot_change_synthetic_flag(api_env):
    org = api_env.bank()
    collateral = api_env.collateral(org)
    api_env.allocation(org, api_env.loan(org), collateral, "10")
    response = api_env.client.patch(
        org_url(org, f"/collaterals/{collateral}"),
        json={"is_synthetic": False},
        headers=api_env.headers(org),
    )
    assert response.status_code == 409


def test_stale_collateral_update_is_rejected(api_env):
    org = api_env.bank()
    headers = api_env.headers(org)
    url = org_url(org, f"/collaterals/{api_env.collateral(org)}")
    version = api_env.client.get(url, headers=headers).json()["updated_at"]
    body = {"city": "Al Barsha", "expected_updated_at": version}
    assert api_env.client.patch(url, json=body, headers=headers).status_code == 200
    body["city"] = "Deira"
    assert api_env.client.patch(url, json=body, headers=headers).status_code == 409


def test_integrity_report_is_clean_for_valid_records(api_env):
    org = api_env.bank()
    loan = api_env.loan(org)
    api_env.allocation(org, loan, api_env.collateral(org), "10")
    response = api_env.client.get(
        org_url(org, "/loan-collateral-integrity"),
        headers=api_env.headers(org, "viewer"),
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "organization_id": str(org),
        "loan_count": 1,
        "allocation_count": 1,
        "error_count": 0,
        "warning_count": 0,
        "issues": [],
    }


def test_integrity_report_finds_every_legacy_problem(api_env):
    org = api_env.bank()
    over = api_env.loan(org, external_ref="OVER")
    api_env.allocation(org, over, api_env.collateral(org), "500000")
    api_env.allocation(org, over, api_env.collateral(org), "300000.01")
    api_env.allocation(
        org, api_env.loan(org, external_ref="CLOSED", status="closed"),
        api_env.collateral(org), "5",
    )
    api_env.allocation(
        org, api_env.loan(org, external_ref="ARCH"),
        api_env.collateral(org, is_archived=True), "5",
    )
    api_env.allocation(
        org, api_env.loan(org, external_ref="MIX"),
        api_env.collateral(org, is_synthetic=False), "5",
    )
    api_env.loan(org, external_ref="BARE")
    api_env.loan(api_env.bank(), external_ref="FOREIGN")

    body = api_env.client.get(
        org_url(org, "/loan-collateral-integrity"), headers=api_env.headers(org)
    ).json()

    assert {(i["code"], i["loan_reference"], i["severity"]) for i in body["issues"]} == {
        ("LOAN_OVER_ALLOCATED", "OVER", "error"),
        ("ALLOCATION_ON_ENDED_LOAN", "CLOSED", "error"),
        ("ALLOCATION_ON_ARCHIVED_COLLATERAL", "ARCH", "error"),
        ("SYNTHETIC_MISMATCH", "MIX", "error"),
        ("ACTIVE_LOAN_WITHOUT_COLLATERAL", "BARE", "warning"),
    }
    assert body["error_count"] == 4
    assert body["warning_count"] == 1


def test_integrity_report_is_organization_scoped(api_env):
    response = api_env.client.get(
        org_url(uuid.uuid4(), "/loan-collateral-integrity"),
        headers=api_env.headers(api_env.bank()),
    )
    assert response.status_code == 404
