
def test_audit_api_sanitizes_camel_case_sensitive_keys(audit_client):
    organization_id = create_bank(
        audit_client,
        "Audit CamelCase Sanitization Bank",
    )
    headers = create_user_and_login(
        audit_client,
        organization_id,
    )

    create_event(
        audit_client,
        organization_id,
        after_data={
            "externalRef": "SAFE-001",
            "accessToken": "must-not-be-returned",
            "passwordHash": "must-not-be-returned",
            "clientSecret": "must-not-be-returned",
            "JWTSecret": "must-not-be-returned",
            "nested": {
                "refreshToken": "must-not-be-returned",
                "city": "Dubai",
            },
        },
    )

    response = audit_client.get(
        f"/api/v1/organizations/{organization_id}/audit-logs",
        headers=headers,
    )

    assert response.status_code == 200

    data = response.json()[0]["after_data"]

    assert data["externalRef"] == "SAFE-001"
    assert "accessToken" not in data
    assert "passwordHash" not in data
    assert "clientSecret" not in data
    assert "JWTSecret" not in data
    assert "refreshToken" not in data["nested"]
    assert data["nested"]["city"] == "Dubai"
