from __future__ import annotations

import os
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text


def test_upgrade_all(migrated_url: str) -> None:
    tables = set(inspect(create_engine(migrated_url)).get_table_names())
    assert {"tenants", "api_keys", "spaces", "rate_windows", "decisions", "observations",
            "webhook_configs", "deliveries", "billing_accounts", "monthly_usage", "billing_events",
            "meter_outbox", "billing_batches", "audit_operations", "ledger_events"} <= tables


def test_downgrade_roundtrip(migrated_url: str) -> None:
    config = Config("alembic.ini")
    command.downgrade(config, "base")
    assert set(inspect(create_engine(migrated_url)).get_table_names()) == {"alembic_version"}
    command.upgrade(config, "head")
    assert "audit_operations" in inspect(create_engine(migrated_url)).get_table_names()


@pytest.mark.parametrize("table,columns", [
    ("tenants", {"id", "email", "zdr", "created_at"}),
    ("api_keys", {"tenant_id", "key_hash", "role", "revoked_at"}),
    ("spaces", {"tenant_id", "shape", "tensor", "tensor_cold", "revision", "scorer_runtime", "checkpoint_mac", "evidence_policy"}),
    ("decisions", {"receipt_id", "tenant_id", "tenant_zdr", "factors", "request_hash", "mac_key_version"}),
    ("observations", {"receipt_id", "evidence_id", "evidence_hash", "verdict", "response", "evidence_source"}),
    ("billing_accounts", {"tenant_id", "allowed_cidrs"}),
    ("audit_operations", {"tenant_id", "seq", "previous_digest", "digest"}),
])
def test_required_columns(migrated_url: str, table: str, columns: set[str]) -> None:
    names = {c["name"] for c in inspect(create_engine(migrated_url)).get_columns(table)}
    assert columns <= names


def test_final_label_unique_index(migrated_url: str) -> None:
    indexes = inspect(create_engine(migrated_url)).get_indexes("observations")
    assert any(i["name"] == "one_final_label" and i["unique"] for i in indexes)


def test_zdr_check_present(migrated_url: str) -> None:
    checks = inspect(create_engine(migrated_url)).get_check_constraints("decisions")
    assert any(c["name"] == "ck_decision_factors_sqlite" for c in checks)


def test_tenant_scope_and_zdr_foreign_keys(migrated_url: str) -> None:
    keys = inspect(create_engine(migrated_url)).get_foreign_keys("decisions")
    pairs = {(tuple(key["constrained_columns"]), tuple(key["referred_columns"])) for key in keys}
    assert (("tenant_id", "space_id"), ("tenant_id", "id")) in pairs
    assert (("tenant_id", "tenant_zdr"), ("id", "zdr")) in pairs


def test_sqlite_shape_and_reference_checks(migrated_url: str) -> None:
    inspector = inspect(create_engine(migrated_url))
    space_checks = {check["name"] for check in inspector.get_check_constraints("spaces")}
    decision_checks = {check["name"] for check in inspector.get_check_constraints("decisions")}
    assert {"ck_space_shape_sqlite", "ck_space_tensors_sqlite", "ck_space_tensor_size_sqlite"} <= space_checks
    assert "ck_space_evidence_policy" in space_checks
    assert "ck_reference_tags_sqlite" in decision_checks
    assert "ck_observation_evidence_source" in {
        check["name"] for check in inspector.get_check_constraints("observations")}


def test_zdr_policy_database_immutable(migrated_url: str) -> None:
    from sqlalchemy import insert, update
    from sqlalchemy.exc import DBAPIError
    from jm_hosted.db.models import tenants
    engine = create_engine(migrated_url)
    with engine.begin() as connection:
        connection.execute(insert(tenants).values(id="11111111-1111-4111-8111-111111111111",
                                                   email="fixed@example.test", zdr=False))
    with pytest.raises(DBAPIError):
        with engine.begin() as connection:
            connection.execute(update(tenants).where(tenants.c.email == "fixed@example.test").values(zdr=True))


@pytest.mark.skipif(not os.environ.get("JM_TEST_POSTGRES_URL"), reason="requires a PostgreSQL test database")
def test_postgres_ledger_migration_and_commit_visibility(api_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.ext.asyncio import create_async_engine
    from jm_hosted.db.models import decisions, monthly_usage
    from tests.p3_helpers import isolated_app
    from jm_hosted.storage.postgres import PostgresStore
    from tests.p3_helpers import tenant, space, score
    from tests.test_zdr import _verify

    base = make_url(os.environ["JM_TEST_POSTGRES_URL"])
    schema = "jm_ledger_test_" + uuid4().hex
    admin = create_engine(base.set(drivername="postgresql+psycopg2"))
    scoped = admin.url.update_query_dict({"options": f"-csearch_path={schema}"})
    db = create_engine(scoped)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    try:
        config = Config("alembic.ini")
        monkeypatch.setenv("DATABASE_URL", scoped.render_as_string(hide_password=False))
        command.upgrade(config, "head")
        # Both drivers use the private schema; the HTTP client uses asyncpg.
        app_url = base.set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
        monkeypatch.setenv("DATABASE_URL", app_url)
        monkeypatch.setenv("OPERATOR_TOKEN", "test-operator")
        monkeypatch.setenv("KEY_PEPPER", "test-pepper-12345")
        monkeypatch.setenv("ZDR_MASTER_KEY", "x" * 32)
        monkeypatch.setenv("CURSOR_SIGNING_KEY", "k" * 32)
        app = isolated_app(app_url, PostgresStore(app_url, engine=create_async_engine(
            app_url, connect_args={"server_settings": {"search_path": schema}})))
        monkeypatch.setenv("DATABASE_URL", scoped.render_as_string(hide_password=False))
        with TestClient(app) as client:
            tid, headers = tenant(client)
            sid = space(client, headers)
            receipt = score(client, headers, sid)["receipt_id"]
            with db.begin() as conn:
                conn.execute(monthly_usage.update().where(monthly_usage.c.tenant_id == tid).values(plan="pro"))
                original = dict(conn.execute(select(decisions).where(decisions.c.receipt_id == receipt)).mappings().one())
            assert _verify(client, tid, headers, sid, receipt, original["reference_id"]).status_code == 200
            command.downgrade(config, "006_checkout_intents")
            with db.connect() as conn:
                assert conn.execute(select(monthly_usage.c.plan).where(
                    monthly_usage.c.tenant_id == tid)).scalar_one() == "builder"
            command.upgrade(config, "head")
            url = f"/v1/spaces/{sid}/ledger"
            assert client.get("/health").status_code == 200
            # Legacy/direct writers also serialize before the sequence is allocated.
            with db.begin() as writer:
                later = {**original, "receipt_id": str(UUID(int=2**128-1)), "request_key": str(uuid4())}
                writer.execute(decisions.insert().values(**later))
                with pytest.raises(OperationalError, match="lock timeout"):
                    with db.begin() as blocked:
                        blocked.execute(text("SET LOCAL lock_timeout = '200ms'"))
                        blocked.execute(decisions.insert().values(**{**later, "receipt_id": str(uuid4()),
                                                                     "request_key": str(uuid4())}))
                first = client.get(url, headers=headers, params={"limit": 1}).json()
                assert first["items"][0]["event_id"] == receipt
            rest = client.get(url, headers=headers, params={"cursor": first["next_cursor"]}).json()
            assert [i["kind"] for i in rest["items"]] == ["verification"]
            assert rest["next_cursor"] is None
            assert len(client.get(url, headers=headers).json()["items"]) == 3
        command.downgrade(config, "base")
        command.upgrade(config, "head")
    finally:
        db.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()
