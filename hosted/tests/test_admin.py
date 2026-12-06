from __future__ import annotations

import pytest

from tests.p3_helpers import tenant


def test_operator_credential_required(db_client) -> None:
    response = db_client.post("/v1/tenants", json={"email": "new@example.test"})
    assert response.status_code == 401


def test_create_tenant_returns_owner_key(db_client) -> None:
    tid, headers = tenant(db_client, zdr=True)
    assert len(tid) == 36
    assert headers["Authorization"].startswith("Bearer ")


@pytest.mark.parametrize("role", ["owner", "scorer", "verifier"])
def test_create_role_key(db_client, role: str) -> None:
    tid, headers = tenant(db_client)
    response = db_client.post(f"/v1/tenants/{tid}/keys", headers=headers, json={"role": role})
    assert response.status_code == 201
    assert len(response.json()["api_key"]) >= 32


def test_reject_invalid_role(db_client) -> None:
    tid, headers = tenant(db_client)
    assert db_client.post(f"/v1/tenants/{tid}/keys", headers=headers, json={"role": "admin"}).status_code == 422


def test_foreign_tenant_admin_404(db_client) -> None:
    a, ha = tenant(db_client)
    b, hb = tenant(db_client)
    assert db_client.get(f"/v1/tenants/{a}/usage", headers=hb).status_code == 404


def test_usage_summary(db_client) -> None:
    tid, headers = tenant(db_client)
    response = db_client.get(f"/v1/tenants/{tid}/usage", headers=headers)
    assert response.status_code == 200 and response.json()["decisions_used"] == 0
    assert response.json()["decision_limit"] == 10_000
