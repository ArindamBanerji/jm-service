"""Space retirement frees capacity without losing billing or audit history."""
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url

from jm_hosted.main import create_app
from jm_hosted.routers import health as health_router

from jm_hosted.db.models import spaces
from tests.p3_helpers import score, space, tenant


def test_deletion_frees_quota_and_name(db_client: TestClient, migrated_url: str) -> None:
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    score(db_client, owner, sid)
    path = f"/v1/spaces/{sid}"
    assert db_client.delete(path, headers=owner).status_code == 204
    assert db_client.delete(path, headers=owner).status_code == 404
    assert db_client.get("/v1/spaces", headers=owner).json()["items"] == []
    assert db_client.get(path + "/gate", headers=owner).status_code == 404
    assert db_client.get(path + "/jev/report", headers=owner).status_code == 404
    usage = db_client.get(f"/v1/tenants/{tid}/usage", headers=owner).json()
    assert (usage["spaces_used"], usage["decisions_used"]) == (0, 1)
    replacement = space(db_client, owner)
    assert replacement != sid
    assert db_client.get(f"/v1/tenants/{tid}/usage", headers=owner).json()["spaces_used"] == 1
    engine = create_engine(migrated_url)
    with engine.connect() as conn:
        rows = {sid: deleted for sid, deleted in conn.execute(select(spaces.c.id, spaces.c.deleted_at)
                                 .where(spaces.c.tenant_id == tid))}
    engine.dispose()
    assert rows[sid] is not None and rows[replacement] is None
    with pytest.raises(RuntimeError, match="deleted spaces"):
        command.downgrade(Config("alembic.ini"), "012_evidence_policy")
    assert db_client.get("/health").status_code == 503
    command.upgrade(Config("alembic.ini"), "head")
    assert db_client.get("/health").status_code == 200


def test_only_owning_tenant_owner_can_delete(db_client: TestClient) -> None:
    tid, owner = tenant(db_client)
    _, other = tenant(db_client)
    sid = space(db_client, owner)
    assert db_client.delete(f"/v1/spaces/{sid}", headers=other).status_code == 404
    key = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"}).json()["api_key"]
    assert db_client.delete(f"/v1/spaces/{sid}", headers={"Authorization": "Bearer " + key}).status_code == 403
    assert db_client.get(f"/v1/tenants/{tid}/usage", headers=owner).json()["spaces_used"] == 1


def test_fixture_space_quota_and_delete(client, headers, sample_space_config):
    path = "/v1/spaces"
    sid = client.post(path, headers=headers, json=sample_space_config).json()["id"]
    other = {**sample_space_config, "name": "replacement"}
    assert client.post(path, headers=headers, json=other).status_code == 409
    assert client.delete(f"{path}/{sid}", headers=headers).status_code == 204
    assert client.post(path, headers=headers, json=other).status_code == 201


def test_railway_schema_upgrade_and_space_lifecycle(recovery_postgres_url, api_environment, monkeypatch):
    monkeypatch.setattr(
        health_router,
        "HEAD",
        ScriptDirectory.from_config(Config("alembic.ini")).get_current_head(),
    )
    base = make_url(recovery_postgres_url).set(drivername="postgresql+psycopg2")
    name = "jm_quota_test_" + uuid4().hex
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.exec_driver_sql(f"CREATE DATABASE {name}")
    try:
        url = base.set(drivername="postgresql", database=name).render_as_string(hide_password=False)
        monkeypatch.setenv("DATABASE_URL", url)
        monkeypatch.setenv("JM_DB_SCHEMA", "jm")
        monkeypatch.setenv("JM_ENV", "production")
        command.upgrade(Config("alembic.ini"), "head")
        with TestClient(create_app()) as api:
            assert api.get("/health").json()["status"] == "ok"
            _, owner = tenant(api)
            sid = space(api, owner)
        with TestClient(create_app()) as restarted:
            assert restarted.delete(f"/v1/spaces/{sid}", headers=owner).status_code == 204
            assert space(restarted, owner) != sid
        db = create_engine(base.set(database=name))
        try:
            with db.connect() as conn:
                assert conn.scalar(text("SELECT version_num FROM jm.jm_alembic_version")) == (
                    ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
                )
                assert conn.scalar(text("SELECT count(*) FROM jm.spaces WHERE deleted_at IS NULL")) == 1
                assert conn.scalar(text("SELECT count(*) FROM jm.spaces WHERE deleted_at IS NOT NULL")) == 1
        finally:
            db.dispose()
    finally:
        with admin.connect() as conn:
            conn.exec_driver_sql(f"DROP DATABASE {name} WITH (FORCE)")
        admin.dispose()
