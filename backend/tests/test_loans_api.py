"""Loan register: creation, updates, isolation, roles and audit."""

from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.models import AuditLog, Loan
from tests.support import org_url


def loan_payload(**changes):
    return {
        "external_ref": "LN-001",
        "borrower_reference": "CIF-77",
        "original_amount": "1000000.00",
        "outstanding_balance": "800000.00",
        "currency": "AED",
        "origination_date": "2025-01-01",
        "maturity_date": "2035-01-01",
        "is_synthetic": True,
        **changes,
    }


@pytest.fixture
def bank(api_env):
    org = api_env.bank()
    return org, api_env.headers(org, "analyst")


def test_create_loan_is_persisted_and_audited(api_env, bank):
    org, headers = bank
    response = api_env.client.post(
        org_url(org, "/loans"), json=loan_payload(), headers=headers
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "active"
    assert Decimal(body["allocated_amount"]) == 0
    assert Decimal(body["unallocated_amount"]) == Decimal("800000")

    with Session(api_env.engine) as db:
        event = db.scalars(select(AuditLog)).one()
    assert event.action == "loan.created"
    assert event.entity_id == body["id"]


def test_duplicate_loan_reference_conflicts_within_bank_only(api_env, bank):
    org, headers = bank
    url = org_url(org, "/loans")
    assert api_env.client.post(url, json=loan_payload(), headers=headers).status_code == 201
    assert api_env.client.post(url, json=loan_payload(), headers=headers).status_code == 409

    other = api_env.bank()
    response = api_env.client.post(
        org_url(other, "/loans"),
        json=loan_payload(),
        headers=api_env.headers(other),
    )
    assert response.status_code == 201


@pytest.mark.parametrize(
    "changes",
    [
        {"original_amount": "0"},
        {"outstanding_balance": "-1"},
        {"outstanding_balance": "1000000.01"},
        {"currency": "aed"},
        {"maturity_date": "2024-12-31"},
        {"status": "paid_off"},
        {"status": "unknown"},
        {"external_ref": "   "},
        {"original_amount": "1.001"},
        {"organization_id": "00000000-0000-0000-0000-000000000001"},
    ],
)
def test_invalid_loans_are_rejected(api_env, bank, changes):
    org, headers = bank
    response = api_env.client.post(
        org_url(org, "/loans"), json=loan_payload(**changes), headers=headers
    )
    assert response.status_code == 422, response.text


@pytest.mark.parametrize("role", ["viewer", "platform_admin"])
def test_non_editors_cannot_write_loans(api_env, role):
    org = api_env.bank()
    loan = api_env.loan(org)
    headers = api_env.headers(org, role)
    url = org_url(org, "/loans")
    assert api_env.client.post(url, json=loan_payload(), headers=headers).status_code == 403
    assert (
        api_env.client.patch(
            f"{url}/{loan}", json={"borrower_reference": "X"}, headers=headers
        ).status_code
        == 403
    )


def test_list_filters_searches_pages_and_reports_totals(api_env, bank):
    org, headers = bank
    for index in range(3):
        api_env.loan(org, external_ref=f"HOME-{index}")
    api_env.loan(org, external_ref="OFFICE-1", status="defaulted")
    api_env.loan(api_env.bank(), external_ref="HOME-OTHER-BANK")
    url = org_url(org, "/loans")

    page = api_env.client.get(url, params={"q": "home", "limit": 2}, headers=headers)
    assert [item["external_ref"] for item in page.json()] == ["HOME-0", "HOME-1"]
    assert page.headers["x-total-count"] == "3"

    defaulted = api_env.client.get(url, params={"status": "defaulted"}, headers=headers)
    assert [item["external_ref"] for item in defaulted.json()] == ["OFFICE-1"]


def test_search_treats_wildcards_literally(api_env, bank):
    org, headers = bank
    api_env.loan(org, external_ref="A%1")
    api_env.loan(org, external_ref="AB1")
    response = api_env.client.get(
        org_url(org, "/loans"), params={"q": "a%"}, headers=headers
    )
    assert [item["external_ref"] for item in response.json()] == ["A%1"]


def test_other_bank_loan_is_not_found(api_env, bank):
    org, headers = bank
    foreign = api_env.loan(api_env.bank())
    url = org_url(org, f"/loans/{foreign}")
    assert api_env.client.get(url, headers=headers).status_code == 404
    assert (
        api_env.client.patch(url, json={"borrower_reference": "X"}, headers=headers).status_code
        == 404
    )


def test_balance_cannot_drop_below_allocated_exposure(api_env, bank):
    org, headers = bank
    loan = api_env.loan(org)
    api_env.allocation(org, loan, api_env.collateral(org), "500000.00")
    url = org_url(org, f"/loans/{loan}")

    rejected = api_env.client.patch(
        url, json={"outstanding_balance": "499999.99"}, headers=headers
    )
    assert rejected.status_code == 409
    assert "500000.00" in rejected.json()["detail"]

    accepted = api_env.client.patch(
        url, json={"outstanding_balance": "500000.00"}, headers=headers
    )
    assert accepted.status_code == 200
    assert Decimal(accepted.json()["unallocated_amount"]) == 0


@pytest.mark.parametrize("status", ["closed", "paid_off"])
def test_loan_with_allocations_cannot_be_ended(api_env, bank, status):
    org, headers = bank
    loan = api_env.loan(org)
    api_env.allocation(org, loan, api_env.collateral(org), "1.00")
    response = api_env.client.patch(
        org_url(org, f"/loans/{loan}"),
        json={"status": status, "outstanding_balance": "0"},
        headers=headers,
    )
    assert response.status_code == 409


def test_paid_off_requires_zero_balance(api_env, bank):
    org, headers = bank
    url = org_url(org, f"/loans/{api_env.loan(org)}")
    assert (
        api_env.client.patch(url, json={"status": "paid_off"}, headers=headers).status_code
        == 422
    )
    done = api_env.client.patch(
        url, json={"status": "paid_off", "outstanding_balance": "0"}, headers=headers
    )
    assert done.status_code == 200


def test_ended_loan_can_only_be_changed_by_admin(api_env, bank):
    org, headers = bank
    url = org_url(org, f"/loans/{api_env.loan(org, status='closed')}")
    change = {"status": "active"}
    assert api_env.client.patch(url, json=change, headers=headers).status_code == 409
    assert (
        api_env.client.patch(url, json=change, headers=api_env.headers(org)).status_code
        == 200
    )


@pytest.mark.parametrize("field", ["currency", "is_synthetic"])
def test_currency_and_origin_are_immutable(api_env, bank, field):
    org, headers = bank
    response = api_env.client.patch(
        org_url(org, f"/loans/{api_env.loan(org)}"),
        json={field: "USD" if field == "currency" else False},
        headers=headers,
    )
    assert response.status_code == 422


def test_stale_update_is_rejected(api_env, bank):
    org, headers = bank
    url = org_url(org, f"/loans/{api_env.loan(org)}")
    version = api_env.client.get(url, headers=headers).json()["updated_at"]

    first = api_env.client.patch(
        url,
        json={"outstanding_balance": "700000", "expected_updated_at": version},
        headers=headers,
    )
    assert first.status_code == 200
    second = api_env.client.patch(
        url,
        json={"outstanding_balance": "600000", "expected_updated_at": version},
        headers=headers,
    )
    assert second.status_code == 409

    with Session(api_env.engine) as db:
        assert db.scalars(select(Loan)).one().outstanding_balance == Decimal("700000")


def test_update_records_before_and_after(api_env, bank):
    org, headers = bank
    api_env.client.patch(
        org_url(org, f"/loans/{api_env.loan(org)}"),
        json={"outstanding_balance": "700000"},
        headers=headers,
    )
    with Session(api_env.engine) as db:
        event = db.scalars(select(AuditLog)).one()
    assert event.action == "loan.updated"
    assert Decimal(event.before_data["outstanding_balance"]) == 800000
    assert Decimal(event.after_data["outstanding_balance"]) == 700000
