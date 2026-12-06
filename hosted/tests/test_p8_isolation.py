from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update

from jm_hosted.db.models import monthly_usage
from jm_hosted.main import create_app
from tests.p3_helpers import tenant, space
from tests.test_webhooks import create, public_dns


def test_foreign_hook_id_is_hidden_in_owned_space(db_client: TestClient, migrated_url: str, monkeypatch) -> None:
    public_dns(monkeypatch)
    ta, a = tenant(db_client)
    tb, b = tenant(db_client)
    sa, sb = space(db_client, a), space(db_client, b)
    engine = create_engine(migrated_url)
    try:
        with engine.begin() as conn:
            conn.execute(update(monthly_usage).where(monthly_usage.c.tenant_id.in_([ta, tb])).values(plan="pro"))
    finally:
        engine.dispose()
    hook = create(db_client, a, sa)
    url = f"/v1/spaces/{sb}/webhooks/{hook['id']}"
    assert db_client.delete(url, headers=b).status_code == 404
    assert db_client.patch(url, headers=b, json={"active": False}).status_code == 404
    items = db_client.get(f"/v1/spaces/{sa}/webhooks", headers=a).json()["items"]
    assert [(i["id"], i["active"]) for i in items] == [(hook["id"], True)]


def test_real_migration_head_is_ready(db_client: TestClient) -> None:
    result = db_client.get("/health")
    assert result.status_code == 200 and result.json()["status"] == "ok"


def test_telemetry_uses_route_template(client: TestClient, caplog) -> None:
    client.get("/sensitive-path-marker")
    client.get("/health")
    endpoints = [r.endpoint for r in caplog.records if r.name == "jm_hosted.telemetry"]
    assert endpoints == ["unmatched", "/health"]


def test_enterprise_api_serves_local_schema_without_cdn_pages(monkeypatch) -> None:
    monkeypatch.setenv("ENTERPRISE_NO_EGRESS", "true")
    with TestClient(create_app(in_memory=True)) as api:
        assert api.get("/docs").status_code == 404
        assert api.get("/redoc").status_code == 404
        assert "paths" in api.get("/openapi.json").json()
