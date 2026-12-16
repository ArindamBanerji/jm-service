"""PostgreSQL recovery rehearsals in disposable, isolated schemas."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
import numpy as np
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, insert, inspect, select, text, update
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.db.models import decisions, metadata, monthly_usage, observations, spaces
from tests.p3_helpers import isolated_app
from jm_hosted.models import SpaceCreate
from jm_hosted.scoring.oracle import TrustedEvidence
from jm_hosted.scoring.scorer_wrapper import score_factors
from jm_hosted.storage.flows import _scorer
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.routers import health as health_router
from tests.p3_helpers import space, tenant


@dataclass
class RecoveryDB:
    client: TestClient
    engine: Engine
    config: Config
    url: URL


@pytest.fixture
def recovery_db(monkeypatch: pytest.MonkeyPatch, recovery_postgres_url: str, api_environment: None) -> Iterator[RecoveryDB]:
    base = make_url(recovery_postgres_url)
    if base.get_backend_name() != "postgresql":
        pytest.fail("Recovery tests require PostgreSQL")
    sync_url = base.set(drivername="postgresql+psycopg2")
    admin = create_engine(sync_url)
    schema = "jm_recovery_" + uuid4().hex
    assert schema.startswith("jm_recovery_") and len(schema) == 44
    with admin.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
    scoped_url = sync_url.update_query_dict({"options": f"-csearch_path={schema}"})
    engine = create_engine(scoped_url)
    config = Config("alembic.ini")
    monkeypatch.setattr(
        health_router, "HEAD", ScriptDirectory.from_config(config).get_current_head()
    )
    monkeypatch.setenv("DATABASE_URL", scoped_url.render_as_string(hide_password=False))
    monkeypatch.setenv("OPERATOR_TOKEN", "test-operator")
    monkeypatch.setenv("KEY_PEPPER", "test-pepper-12345")
    monkeypatch.setenv("ZDR_MASTER_KEY", "x" * 32)
    monkeypatch.setenv("CURSOR_SIGNING_KEY", "k" * 32)
    try:
        command.upgrade(config, "head")
        app_url = base.set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
        monkeypatch.setenv("DATABASE_URL", app_url)
        app = isolated_app(app_url, PostgresStore(app_url, engine=create_async_engine(
            app_url, connect_args={"server_settings": {"search_path": schema}})))
        with TestClient(app) as client:
            yield RecoveryDB(client, engine, config, scoped_url)
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


def _score(db: RecoveryDB, owner: dict[str, str], sid: str, reference: str, value: float = 0.5) -> str:
    response = db.client.post(f"/v1/spaces/{sid}/score",
        headers={**owner, "Idempotency-Key": str(uuid4())},
        json={"reference": {"reference_id": reference}, "category": "routine", "factors": {"age": value}})
    assert response.status_code == 201, response.text
    return response.json()["receipt_id"]


def _verify(db: RecoveryDB, tid: str, owner: dict[str, str], sid: str, receipt: str,
            reference: str, *, factors: dict[str, float] | None = None) -> Any:
    observed = datetime.now(timezone.utc)
    evidence_id = str(uuid4())
    cast(Any, db.client.app).state.evidence[(tid, UUID(receipt), evidence_id)] = TrustedEvidence(
        tenant=tid, receipt_id=UUID(receipt), reference_id=reference, evidence_id=evidence_id,
        observed_at=observed, state="success", successful_action="do")
    body: dict[str, Any] = {"receipt_id": receipt, "evidence_id": evidence_id,
                            "observed_at": observed.isoformat(), "executed_action": "do"}
    if factors is not None:
        body["factors"] = factors
    return db.client.post(f"/v1/spaces/{sid}/verify", headers=owner, json=body)


def _role_keys(db: RecoveryDB, tid: str, owner: dict[str, str], role: str,
               count: int) -> list[dict[str, str]]:
    keys: list[dict[str, str]] = []
    for _ in range(count):
        response = db.client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": role})
        assert response.status_code == 201, response.text
        keys.append({"Authorization": "Bearer " + response.json()["api_key"]})
    return keys


def _snapshot(engine: Engine) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        return {table.name: [dict(row) for row in connection.execute(select(table)).mappings()]
                for table in metadata.sorted_tables}


def _restore(engine: Engine, snapshot: dict[str, list[dict[str, Any]]]) -> None:
    tables = list(metadata.sorted_tables)
    names = ", ".join(f'"{table.name}"' for table in tables)
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE decisions DISABLE TRIGGER USER")
        connection.exec_driver_sql("ALTER TABLE observations DISABLE TRIGGER USER")
        connection.exec_driver_sql(f"TRUNCATE TABLE {names} RESTART IDENTITY CASCADE")
        for table in tables:
            rows = snapshot[table.name]
            if rows:
                writable = [{key: value for key, value in row.items() if table.c[key].computed is None}
                            for row in rows]
                connection.execute(insert(table), writable)
        connection.exec_driver_sql("ALTER TABLE observations ENABLE TRIGGER USER")
        connection.exec_driver_sql("ALTER TABLE decisions ENABLE TRIGGER USER")
        connection.execute(text("SELECT setval(pg_get_serial_sequence('ledger_events','seq'), "
            "coalesce((SELECT max(seq) FROM ledger_events),0)+1, false)"))


def test_r1_database_backup_restore(recovery_db: RecoveryDB) -> None:
    db = recovery_db
    tid, owner = tenant(db.client)
    with db.engine.begin() as connection:
        connection.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(plan="pro"))
    sid = space(db.client, owner)
    scorers = _role_keys(db, tid, owner, "scorer", 4)
    verifiers = _role_keys(db, tid, owner, "verifier", 2)
    for index in range(100):
        receipt = _score(db, scorers[index % 4], sid, f"r1_{index}", 0.3 + (index % 2) * 0.4)
        if index < 50:
            result = _verify(db, tid, verifiers[index % 2], sid, receipt, f"r1_{index}")
            assert result.status_code == 200, result.text
    snapshot = _snapshot(db.engine)
    for index in range(10):
        _score(db, scorers[index % 4], sid, f"r1_later_{index}")
    _restore(db.engine, snapshot)
    with db.engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(decisions)) == 100
        assert connection.scalar(select(func.count()).select_from(observations)) == 50
        assert connection.scalar(select(monthly_usage.c.scored).where(monthly_usage.c.tenant_id == tid)) == 100
        checkpoint = connection.execute(select(spaces).where(spaces.c.id == sid)).mappings().one()
    assert checkpoint["scorer_runtime"]["revision"] == checkpoint["revision"]
    assert db.client.get("/health").status_code == 200
    assert _score(db, scorers[0], sid, "r1_after_restore")


def test_r2_dlj_withdrawal_covered_in_dlj_suite() -> None:
    pytest.skip("DLJ startup purge and restored backup are tested in DLJ tests/test_withdrawal_recovery.py")


def test_r3_zdr_checkpoint_restore(recovery_db: RecoveryDB) -> None:
    db = recovery_db
    # This recovery journey intentionally alternates outcomes to exercise the
    # checkpoint, so its synthetic accuracy is below the product qualification
    # threshold.  Keep qualification from closing the learning gate; regime
    # and qualification thresholds are tested in their dedicated modules.
    cast(Any, db.client.app).state.qualification_engine.theta_min = 0.0
    tid, owner = tenant(db.client, zdr=True)
    with db.engine.begin() as connection:
        connection.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(plan="pro"))
    sid = space(db.client, owner)
    scorers = _role_keys(db, tid, owner, "scorer", 3)
    verifiers = _role_keys(db, tid, owner, "verifier", 3)
    for index in range(50):
        value = 0.25 if index % 2 else 0.75
        receipt = _score(db, scorers[index % 3], sid, f"r3_{index}", value)
        response = _verify(db, tid, verifiers[index % 3], sid, receipt, f"r3_{index}", factors={"age": value})
        assert response.status_code == 200, response.text
    with db.engine.connect() as connection:
        saved = dict(connection.execute(select(spaces).where(spaces.c.id == sid)).mappings().one())
    assert saved["revision"] > 0
    config = SpaceCreate.model_validate(saved["config"])
    expected = score_factors(_scorer(saved, tid, b"x" * 32), np.array([0.73]),
                             config.categories.index("routine"))[0]
    for index in range(10):
        value = 0.3 if index % 2 else 0.8
        receipt = _score(db, scorers[index % 3], sid, f"r3_later_{index}", value)
        response = _verify(db, tid, verifiers[index % 3], sid, receipt, f"r3_later_{index}", factors={"age": value})
        assert response.status_code == 200, response.text
    with db.engine.begin() as connection:
        newer = connection.execute(select(spaces).where(spaces.c.id == sid)).mappings().one()
        assert newer["revision"] > saved["revision"]
        connection.execute(update(spaces).where(spaces.c.id == sid).values(
            revision=saved["revision"], tensor=saved["tensor"],
            scorer_runtime=saved["scorer_runtime"], checkpoint_mac=saved["checkpoint_mac"]))
    receipt = _score(db, scorers[0], sid, "r3_restored", 0.73)
    with db.engine.connect() as connection:
        row = connection.execute(select(decisions).where(decisions.c.receipt_id == receipt)).mappings().one()
    assert row["action"] == expected.action
    assert row["score_response"]["confidence"] == pytest.approx(expected.probability)
    response = _verify(db, tid, verifiers[0], sid, receipt, "r3_restored", factors={"age": 0.73})
    assert response.status_code == 200 and response.json()["learned"] is True
    with db.engine.connect() as connection:
        updated = connection.execute(select(spaces).where(spaces.c.id == sid)).mappings().one()
    assert updated["revision"] == saved["revision"] + 1
    _scorer(updated, tid, b"x" * 32)  # MAC and tensor consistency must still validate.


def test_r4_rollback_007_to_006(recovery_db: RecoveryDB, monkeypatch: pytest.MonkeyPatch) -> None:
    db = recovery_db
    monkeypatch.setenv("DATABASE_URL", db.url.render_as_string(hide_password=False))
    tid, owner = tenant(db.client)
    sid = space(db.client, owner)
    receipt = _score(db, owner, sid, "r4_before")
    assert _verify(db, tid, owner, sid, receipt, "r4_before").status_code == 200
    command.downgrade(db.config, "007_ledger_snapshot")
    assert db.client.get("/health").status_code == 503  # Readiness requires the current head.
    command.downgrade(db.config, "006_checkout_intents")
    assert db.client.get("/health").status_code == 503
    with db.engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(decisions)) == 1
        assert connection.scalar(select(func.count()).select_from(observations)) == 1
        assert not inspect(connection).has_table("ledger_events")
    with db.engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "006_checkout_intents"
        assert connection.scalar(select(func.count()).select_from(decisions)) == 1
        assert connection.scalar(select(func.count()).select_from(observations)) == 1
    command.upgrade(db.config, "head")
    assert db.client.get("/health").status_code == 200
    receipt = _score(db, owner, sid, "r4_after")
    assert _verify(db, tid, owner, sid, receipt, "r4_after").status_code == 200


def test_r5_concurrent_migration_uses_advisory_lock(recovery_db: RecoveryDB,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    db = recovery_db
    monkeypatch.setenv("DATABASE_URL", db.url.render_as_string(hide_password=False))
    command.downgrade(db.config, "base")
    env = os.environ.copy()
    env["DATABASE_URL"] = db.url.render_as_string(hide_password=False)
    processes: list[subprocess.Popen[str]] = []
    try:
        with db.engine.begin() as blocker:
            blocker.execute(text("SELECT pg_advisory_xact_lock(" 
                "hashtextextended(current_database() || ':' || current_schema(), 0))"))
            for _ in range(2):
                processes.append(subprocess.Popen([sys.executable, "-m", "alembic", "upgrade", "head"],
                    env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))
            time.sleep(0.5)
            assert all(process.poll() is None for process in processes)
        for process in processes:
            output, _ = process.communicate(timeout=90)
            assert process.returncode == 0, output
        with db.engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
                ScriptDirectory.from_config(db.config).get_current_head())
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
                process.communicate(timeout=5)
