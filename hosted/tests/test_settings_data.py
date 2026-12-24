from datetime import date, datetime, timezone

from tests.ops_helpers import set_plan
from tests.test_policy_routing import api, create, score
from tests.test_webhooks import create as subscribe, public_dns


def test_usage_detail_is_optional_and_tenant_scoped(api):
    client, auth = api
    space = create(api, "admin")
    score(api, None, "/v1/spaces/" + space["id"] + "/score").raise_for_status()
    assert "daily" not in client.get("/v1/usage", headers=auth).json()
    data = client.get("/v1/usage?details=true", headers=auth).json()
    assert data["key_role"] == "owner" and data["space_limit"] == data["spaces_limit"] == 15
    assert len(data["daily"]) == 30 and sum(r["count"] for r in data["daily"]) == 1
    assert date.fromisoformat(data["daily"][-1]["day"]) == datetime.now(timezone.utc).date()


def test_signed_test_event_only_for_active_owned_subscription(client, headers, created_space, monkeypatch):
    set_plan(client, "tenant-a", "business")
    set_plan(client, "tenant-b", "business")
    public_dns(monkeypatch)
    item = subscribe(client, headers, created_space)
    path = f"/v1/spaces/{created_space}/webhooks/{item['id']}"
    delivered = []

    async def send(row, stamp):
        assert datetime.fromisoformat(stamp).tzinfo is not None
        delivered.append(row)
        return 204

    monkeypatch.setattr("jm_hosted.worker._send", send)
    assert client.post(path+"/test", headers={"X-API-Key":"demo-owner-b"}).status_code == 404
    assert client.post(path+"/test", headers=headers).json() == {"status_code":204}
    assert delivered[0]["payload"] == {"event":"webhook.test", "space_id":created_space}
    assert delivered[0]["secret_ciphertext"] and delivered[0]["url"] == item["url"]
    client.delete(path, headers=headers).raise_for_status()
    assert client.post(path+"/test", headers=headers).status_code == 404
    assert len(delivered) == 1


def test_pricing_link_opens_without_tenant_credentials(db_client):
    response = db_client.get("/jm/pricing")
    assert response.status_code == 200 and "Compare plans" in response.text
    assert db_client.get("/v1/usage").status_code == 401
