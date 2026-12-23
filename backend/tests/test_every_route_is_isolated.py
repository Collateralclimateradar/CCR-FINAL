"""Every organization route must refuse strangers, including routes added later."""

import re
import uuid

import pytest
from fastapi import FastAPI

from ccr.api.v1 import api_router

PREFIX = "/api/v1/organizations/{organization_id}"


def organization_routes():
    """Read the routes from the API description, so that none is forgotten.

    The development routes have no sign-in and are never served in
    production, so this uses the production router only.
    """
    production = FastAPI()
    production.include_router(api_router, prefix="/api/v1")
    return sorted(
        (method.upper(), path)
        for path, operations in production.openapi()["paths"].items()
        if path.startswith(PREFIX)
        for method in operations
    )


def fill(path, organization_id):
    path = path.replace("{organization_id}", str(organization_id))
    return re.sub(r"\{\w+\}", str(uuid.uuid4()), path)


def test_the_route_list_is_complete():
    paths = {path for _, path in organization_routes()}
    for name in ("collaterals", "loans", "users", "audit-logs",
                 "climate-screening-runs", "collateral-climate-exposure"):
        assert f"{PREFIX}/{name}" in paths


@pytest.mark.parametrize("method,path", organization_routes())
def test_a_route_requires_a_sign_in(api_env, method, path):
    response = api_env.client.request(method, fill(path, api_env.bank("Bank One")))
    assert response.status_code == 401, response.text


@pytest.mark.parametrize("role", ["admin", "platform_admin"])
@pytest.mark.parametrize("method,path", organization_routes())
def test_a_route_hides_other_organizations(api_env, method, path, role):
    target = api_env.bank("Bank One")
    stranger = api_env.headers(api_env.bank("Bank Two"), role)
    response = api_env.client.request(method, fill(path, target), headers=stranger)
    # 403 means that the role is refused before any organization is read.
    # 422 means the same for an invalid request.
    assert response.status_code in (403, 404, 422), response.text
    missing = api_env.client.request(
        method, fill(path, uuid.uuid4()), headers=stranger
    )
    # A stranger cannot tell whether the other bank exists.
    assert response.status_code == missing.status_code
