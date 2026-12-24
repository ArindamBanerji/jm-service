from __future__ import annotations

import pytest
from sqlalchemy import select, update
from jm_hosted.db.models import audit_operations, billing_accounts, tenants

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


def _operator_set_tier(db_client, tenant_id: str, plan: str):
    return db_client.post("/v1/admin/set-tier", headers={"Authorization": "Bearer test-operator"},
                          json={"tenant_id": tenant_id, "plan": plan})


def test_operator_set_tier_to_pro(db_client) -> None:
    tid, headers = tenant(db_client)
    response = _operator_set_tier(db_client, tid, "pro")
    assert response.status_code == 200, response.text
    assert response.json() == {"tenant_id": tid, "plan": "pro", "previous_plan": "free"}
    assert db_client.get("/v1/usage", headers=headers).json()["quota"] == 500_000


def test_operator_set_tier_to_business(db_client) -> None:
    tid, headers = tenant(db_client)
    response = _operator_set_tier(db_client, tid, "business")
    assert response.status_code == 200, response.text
    usage = db_client.get("/v1/usage", headers=headers).json()
    assert usage["plan"] == "business" and usage["quota"] == 500_000


def test_operator_set_tier_back_to_free(db_client) -> None:
    tid, headers = tenant(db_client)
    assert _operator_set_tier(db_client, tid, "pro").status_code == 200
    response = _operator_set_tier(db_client, tid, "free")
    assert response.status_code == 200, response.text
    assert response.json()["previous_plan"] == "pro"
    assert db_client.get("/v1/usage", headers=headers).json()["quota"] == 10_000


def test_operator_set_tier_requires_operator(db_client) -> None:
    tid, headers = tenant(db_client)
    response = db_client.post("/v1/admin/set-tier", headers=headers,
                              json={"tenant_id": tid, "plan": "pro"})
    assert response.status_code == 401
    assert db_client.get("/v1/usage", headers=headers).json()["plan"] == "free"


def test_operator_set_tier_invalid_plan(db_client) -> None:
    tid, _ = tenant(db_client)
    assert _operator_set_tier(db_client, tid, "unrecognized").status_code == 422


def test_operator_set_tier_missing_tenant(db_client) -> None:
    assert _operator_set_tier(db_client, "00000000-0000-0000-0000-000000000000", "pro").status_code == 404
    assert _operator_set_tier(db_client, "bad-uuid", "pro").status_code == 404


def test_operator_set_tier_usage_reflects(db_client) -> None:
    tid, headers = tenant(db_client)
    response = _operator_set_tier(db_client, tid, "pro")
    assert response.status_code == 200, response.text
    usage = db_client.get("/v1/usage", headers=headers)
    assert usage.status_code == 200
    assert usage.json()["tenant_id"] == tid
    assert usage.json()["plan"] == "pro" and usage.json()["quota"] == 500_000


@pytest.mark.asyncio
async def test_operator_override_keeps_paddle_identifiers_and_audits(db_client) -> None:
    tid, _ = tenant(db_client)
    store = db_client.app.state.store
    async with store.sessions.begin() as session:
        await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tid)
                              .values(paddle_subscription_id="sub_existing"))
        await session.execute(update(tenants).where(tenants.c.id == tid)
                              .values(paddle_customer_id="ctm_existing"))
    assert _operator_set_tier(db_client, tid, "pro").status_code == 200
    async with store.sessions() as session:
        account = (await session.execute(select(billing_accounts).where(
            billing_accounts.c.tenant_id == tid))).mappings().one()
        customer_id = (await session.execute(select(tenants.c.paddle_customer_id).where(
            tenants.c.id == tid))).scalar_one()
        operations = (await session.execute(select(audit_operations.c.operation).where(
            audit_operations.c.tenant_id == tid))).scalars().all()
    assert account["paddle_subscription_id"] == "sub_existing"
    assert customer_id == "ctm_existing"
    assert account["pending_plan"] is None and account["effective_at"] is None
    assert account["account_status"] == "active"
    assert "OPERATOR_TIER_OVERRIDE" in operations
