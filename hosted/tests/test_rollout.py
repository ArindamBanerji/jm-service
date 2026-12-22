"""Exercise real lifespans against a migrated database across a rollout and rollback."""

from collections.abc import Iterator
from datetime import timedelta
from functools import partial
from pathlib import Path
import json
import re
from time import monotonic, sleep

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select, update
from sqlalchemy.engine import Engine
from typing import Any
from uuid import uuid4

from cryptography.fernet import Fernet

from jm_hosted.config import Settings
from jm_hosted.db.models import brain_jobs, brain_jobs_archive, brain_sources, expertise_scans
from jm_hosted.main import create_app
from jm_hosted.storage.expertise_retention import sweep
from jm_hosted.timing import server_now
from tests.test_async_scan import engine_call, enqueue, finished
from tests.test_brain_engine import build_pilot, queued_pilot as queued_pilot, submit
from tests.test_expertise_scan import Pilot
from tests.test_extractor_registry import Registry, registry as registry
from tests.test_webhook_adapter import RESULT, response, transport


@pytest.fixture
def queue_sql() -> Iterator[list[str]]:
    queries: list[str] = []

    def capture(
        conn: Any, cursor: Any, statement: str, params: Any, context: Any, many: bool
    ) -> None:
        match = re.search(
            r"\bbrain_(jobs|jobs_archive|sources|scan_keys|scan_budget)\b",
            statement,
            re.I,
        )
        if match:
            queries.append(statement.split()[0] + " " + match.group())

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        yield queries
    finally:
        event.remove(Engine, "before_cursor_execute", capture)


@pytest.fixture
def pilot(
    migrated_url: str,
    api_environment: None,
    monkeypatch: pytest.MonkeyPatch,
    queue_sql: list[str],
) -> Iterator[Pilot]:
    monkeypatch.delenv("BRAIN_ENGINE_ENABLED", raising=False)
    monkeypatch.setenv("JM_DB_SCHEMA", "jm")
    assert not Settings().brain_engine_enabled
    with TestClient(create_app()) as client:
        yield build_pilot(client, migrated_url)


def test_engine_default_sync_without_queue(
    pilot: Pilot,
    registry: Registry,
    queue_sql: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    p = pilot
    assert p.d.state.brain_engine is None and p.d.client.portal
    reply = submit(p, p.body())
    assert reply.status_code == 200 and reply.json()["eligible_segments"] == 1
    assert finished(p, reply.json()["scan_id"])["status"] == "done"
    info = registry.register()
    registry.provision()
    p.bundle.update(
        extractor="remote",
        registration_id=info["registration_id"],
        registration_revision=2,
        provider_region="us",
        provider_retention_days=0,
    )
    transport(monkeypatch, lambda req: response(json.dumps(RESULT).encode()))
    remote = submit(p, {**p.body(), "extractor": "remote"})
    assert remote.status_code == 200 and remote.json()["eligible_segments"] == 1
    p.d.client.portal.call(partial(sweep, p.d.state))
    assert (
        p.d.client.delete("/v1/entities/" + p.d.eid, headers=p.d.headers).status_code
        == 204
    )
    assert p.d.client.delete(p.d.base, headers=p.d.headers).status_code == 204
    p.d.client.portal.call(p.d.state.store.delete, p.d.tenant)
    assert not queue_sql, f"Default mode issued queue SQL: {sorted(set(queue_sql))}"


def test_engine_enabled_runs_scheduled_work(queued_pilot: Pilot) -> None:
    p = queued_pilot
    assert p.d.url and p.d.client.portal
    sid = enqueue(p)
    engine_call(p, "start")
    assert finished(p, sid)["eligible_segments"] == 1
    health = p.d.client.get("/health/deep", headers=p.d.headers)
    assert health.is_success and health.json()["brain_engine"]["last_heartbeat"]
    engine_call(p, "stop")
    db = create_engine(p.d.url)
    try:
        with db.begin() as c:
            c.execute(
                update(brain_jobs)
                .filter_by(id=sid)
                .values(completed_at=server_now() - timedelta(days=8))
            )
            c.execute(
                update(expertise_scans)
                .filter_by(id=sid)
                .values(expires_at=server_now() - timedelta(minutes=1))
            )
        engine_call(p, "start")
        deadline = monotonic() + 15
        while monotonic() < deadline:
            with db.connect() as c:
                done = set(
                    c.scalars(
                        select(brain_jobs.c.job_type).filter_by(
                            tenant_id=p.d.tenant, status="done"
                        )
                    )
                )
                if {"cleanup_stale_hints", "archive_old_jobs"} <= done:
                    assert (
                        c.scalar(select(brain_jobs_archive.c.id).filter_by(id=sid))
                        == sid
                    )
                    assert (
                        c.scalar(select(expertise_scans.c.status).filter_by(id=sid))
                        == "expired"
                    )
                    break
            sleep(0.05)
        else:
            pytest.fail("Scheduler did not complete cleanup and archival")
    finally:
        db.dispose()


def test_rollback_preserves_pending_work(
    migrated_url: str,
    api_environment: None,
    monkeypatch: pytest.MonkeyPatch,
    queue_sql: list[str],
) -> None:
    on = Settings(
        brain_engine_enabled=True, jm_db_schema="jm", entity_features_enabled=True
    )
    monkeypatch.setenv("JM_EXTRACTOR_ENCRYPTION_KEY", Fernet.generate_key().decode())
    calls = []

    def deliver(req: Any) -> Any:
        calls.append(req.url)
        return response(json.dumps(RESULT).encode())

    transport(monkeypatch, deliver)
    with TestClient(create_app(settings=on)) as client:
        p = build_pilot(client, migrated_url)
        policy_url = p.d.base + "/expertise/policy"
        policy = client.get(policy_url, headers=p.d.headers).json()
        assert client.put(
            policy_url,
            headers=p.d.headers,
            json={**policy, "external_extraction": True},
        ).is_success
        reg = Registry(
            p.d,
            dict(
                name="remote",
                version="1.0.0",
                kind="webhook",
                formats=["structured"],
                destination="https://93.184.216.34/extract",
                credential_ref=str(uuid4()),
                source_refs=[p.ref],
                region="us",
                retention_days=0,
            ),
        )
        info = reg.register()
        reg.provision()
        p.bundle.update(
            extractor="remote",
            registration_id=info["registration_id"],
            registration_revision=2,
            provider_region="us",
            provider_retention_days=0,
        )
        source = {**p.body(), "extractor": "remote"}
        engine_call(p, "stop")
        pending = submit(p, source)
        assert pending.status_code == 202
        sid = pending.json()["scan_id"]
        other = submit(p, {**source, "source_version": 3})
        assert other.status_code == 202
        expiring = other.json()["scan_id"]
    # A pending source from the previous release must survive the data migration.
    hosted = Path(__file__).resolve().parents[1]
    config = Config(str(hosted / "alembic.ini"))
    config.set_main_option("script_location", str(hosted / "migrations"))
    off = on.model_copy(update={"brain_engine_enabled": False})
    db = create_engine(migrated_url)
    try:
        command.downgrade(config, "049_brain_jobs")
        with db.connect() as c:
            original = c.scalar(select(brain_sources.c.envelope).filter_by(id=sid))
            assert original and original["ct"]
            assert c.scalar(select(expertise_scans.c.payload).filter_by(id=sid)) is None
        command.upgrade(config, "head")
        with db.connect() as c:
            assert c.scalar(select(expertise_scans.c.payload).filter_by(id=sid)) == original
            assert c.scalar(select(brain_sources.c.envelope).filter_by(id=sid)) == {}
        queue_sql.clear()
        with TestClient(create_app(settings=off)) as client:
            p.d.client = client
            p.d.state.entity_feature_tenants.add(p.d.tenant)
            assert p.d.state.brain_engine is None
            url = p.d.base + "/expertise/scans/" + sid
            assert client.get(url, headers=p.d.headers).status_code == 202
            assert (
                client.get(url + "/status", headers=p.d.headers).json()
                == pending.json()
            )
            replay = submit(p, source)
            assert (
                replay.status_code == 202
                and replay.json() == pending.json()
                and not calls
            )
            reply = submit(p, {**source, "source_version": 2})
            assert reply.is_success and reply.json()["eligible_segments"] == 1
            with db.begin() as c:
                c.execute(
                    update(expertise_scans)
                    .filter_by(id=expiring)
                    .values(expires_at=server_now() - timedelta(minutes=1))
                )
            assert client.portal
            client.portal.call(partial(sweep, p.d.state))
            with db.connect() as c:
                erased = c.execute(
                    select(
                        expertise_scans.c.status, expertise_scans.c.payload
                    ).filter_by(id=expiring)
                ).one()
                assert tuple(erased) == ("expired", None)
            assert not queue_sql, sorted(set(queue_sql))
            with db.connect() as c:
                job = c.execute(
                    select(brain_jobs.c.status, brain_jobs.c.attempts).filter_by(id=sid)
                ).one()
                assert tuple(job) == ("pending", 0)
        with TestClient(create_app(settings=on)) as client:
            p.d.client = client
            p.d.state.entity_feature_tenants.add(p.d.tenant)
            assert finished(p, sid)["eligible_segments"] == 1 and len(calls) == 2
    finally:
        db.dispose()
