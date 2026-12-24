from tests.p3_helpers import tenant


def test_credentials_share_tenant_budget_but_tenants_are_independent(db_client):
    first, owner = tenant(db_client)
    _, other = tenant(db_client)
    issued = db_client.post(f"/v1/tenants/{first}/keys", headers=owner, json={"role": "owner"})
    second_key = {"Authorization": "Bearer " + issued.json()["api_key"]}
    for i in range(9):
        assert db_client.get("/v1/spaces", headers=owner if i % 2 else second_key).status_code == 200
    assert db_client.get("/v1/spaces", headers=second_key).status_code == 429
    assert db_client.get("/v1/spaces", headers=other).headers["X-RateLimit-Remaining"] == "9"
