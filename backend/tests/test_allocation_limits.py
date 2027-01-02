"""What an allocation of a loan to a property refuses."""

import uuid
from decimal import Decimal

import pytest

from tests.support import org_url


@pytest.fixture
def allocation(api_env):
    bank = api_env.bank()
    loan = api_env.loan(bank)
    item = api_env.collateral(bank)
    base = org_url(bank, f"/loans/{loan}/collateral-allocations")
    return api_env, bank, loan, item, base, api_env.headers(bank)


@pytest.mark.parametrize("amount", [
    "0", "-5", "1.001", "NaN", "Infinity", "1e30", "12345678901234567890", "abc",
])
def test_unusable_amounts_are_refused(allocation, amount):
    env, _, _, item, base, headers = allocation
    answer = env.client.post(base, headers=headers, json={
        "collateral_id": str(item), "allocated_exposure_amount": amount,
    })
    assert answer.status_code == 422
    assert env.client.get(base, headers=headers).json() in ([], {"allocations": []})


def test_unknown_records_and_doubles_are_refused(allocation):
    env, bank, loan, item, base, headers = allocation
    body = {"collateral_id": str(item), "allocated_exposure_amount": "1"}
    nobody = str(uuid.uuid4())

    def post(url=base, **values):
        return env.client.post(url, headers=headers, json=body | values).status_code

    assert post(collateral_id=nobody) == 404
    assert post(base.replace(str(loan), nobody)) == 404
    assert post() == 201
    assert post() == 409
    change = {"allocated_exposure_amount": "2"}
    assert env.client.patch(
        f"{base}/{nobody}", headers=headers, json=change
    ).status_code == 404
    assert env.client.delete(f"{base}/{nobody}", headers=headers).status_code == 404


def test_an_ended_loan_keeps_its_allocations(api_env):
    bank = api_env.bank()
    loan = api_env.loan(bank, status="closed")
    item = api_env.allocation(bank, loan, api_env.collateral(bank), Decimal("1"))
    url = org_url(bank, f"/loans/{loan}/collateral-allocations/{item}")
    headers = api_env.headers(bank)
    assert api_env.client.patch(
        url, headers=headers, json={"allocated_exposure_amount": "2"}
    ).status_code == 422
    assert api_env.client.delete(url, headers=headers).status_code == 422
