"""Security behavior under concurrent requests against migrated PostgreSQL."""
from __future__ import annotations

import asyncio
import secrets
import tempfile
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from time import time
from uuid import UUID, uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from dakshineshwari_common.auth import hash_key
from dakshineshwari_common.pii_validator import validate_no_pii
from fastapi import FastAPI
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.db.models import decisions, monthly_usage, observations
from tests.p3_helpers import isolated_app
from jm_hosted.middleware import auth as auth_middleware
from jm_hosted.scoring.oracle import TrustedEvidence
from jm_hosted.storage.postgres import PostgresStore


@pytest.fixture
def security_db(recovery_postgres_url: str, api_environment: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, str, str]]:
    """Use the guarded local PostgreSQL target in an isolated migrated schema."""
    base = make_url(recovery_postgres_url)
    schema = "jm_security_" + uuid4().hex
    admin = create_engine(base.set(drivername="postgresql+psycopg2"))
    with admin.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
    scoped = base.set(drivername="postgresql+psycopg2").update_query_dict(
        {"options": f"-csearch_path={schema}"})
    monkeypatch.setenv("DATABASE_URL", scoped.render_as_string(hide_password=False))
    command.upgrade(Config("alembic.ini"), "head")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("JM_ENV", "development")
    pepper = secrets.token_urlsafe(32)
    monkeypatch.setenv("KEY_PEPPER", pepper)
    monkeypatch.setenv("ZDR_MASTER_KEY", secrets.token_urlsafe(32))
    try:
        yield recovery_postgres_url, schema, pepper
    finally:
        with admin.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


@asynccontextmanager
async def _service(security_db: tuple[str, str, str]) -> AsyncIterator[tuple[httpx.AsyncClient, PostgresStore, FastAPI]]:
    url, schema, _ = security_db
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    store = PostgresStore(url, engine=engine)
    app = isolated_app(url, store)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://testserver") as client:
            yield client, store, app
    finally:
        await store.close()


async def _tenant(store: PostgresStore, pepper: str) -> tuple[str, str]:
    raw_key = secrets.token_urlsafe(32)
    tenant_id = await store.provision_tenant(f"{uuid4()}@example.test", False, hash_key(raw_key, pepper))
    return tenant_id, raw_key


async def _space(client: httpx.AsyncClient, raw_key: str) -> str:
    response = await client.post("/v1/spaces", headers={"Authorization": "Bearer " + raw_key},
        json={"name": "security", "categories": ["routine"], "actions": ["do", "wait"],
              "factors": ["age"], "oracle_policy": "fixture"})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def _score(client: httpx.AsyncClient, raw_key: str, space_id: str, index: int,
                 tags: list[str] | None = None) -> httpx.Response:
    return await client.post(f"/v1/spaces/{space_id}/score",
        headers={"Authorization": "Bearer " + raw_key, "Idempotency-Key": str(uuid4())},
        json={"reference": {"reference_id": f"case_{index}_{uuid4().hex[:8]}",
                            "reference_tags": tags or []},
              "category": "routine", "factors": {"age": 0.5}})


@pytest.mark.asyncio
async def test_sec1_tenant_isolation_under_concurrent_load(security_db: tuple[str, str, str]) -> None:
    async with _service(security_db) as (client, store, app):
        _, _, pepper = security_db
        owners: list[tuple[str, str, str]] = []
        for _ in range(5):
            tenant_id, key = await _tenant(store, pepper)
            owners.append((tenant_id, key, await _space(client, key)))
        responses = await asyncio.gather(*(
            _score(client, key, space_id, tenant_index * 10 + index)
            for tenant_index, (_, key, space_id) in enumerate(owners)
            for index in range(10)))
        assert len(responses) == 50 and all(response.status_code == 201 for response in responses), [
            response.status_code for response in responses]
        for tenant_index, (tenant_id, key, space_id) in enumerate(owners):
            scored = responses[tenant_index * 10]
            receipt = UUID(scored.json()["receipt_id"])
            decision = await store.decision(tenant_id, str(receipt))
            assert decision is not None
            evidence_id = "evidence_" + uuid4().hex
            observed = datetime.now(timezone.utc)
            app.state.evidence[(tenant_id, receipt, evidence_id)] = TrustedEvidence(
                tenant_id, receipt, decision["reference_id"], evidence_id,
                observed, "success", decision["action"])
            verified = await client.post(f"/v1/spaces/{space_id}/verify",
                headers={"Authorization": "Bearer " + key},
                json={"receipt_id": str(receipt), "evidence_id": evidence_id,
                      "observed_at": observed.isoformat(), "executed_action": decision["action"]})
            assert verified.status_code == 200, verified.text
        async with store.sessions() as session:
            for tenant_id, _, space_id in owners:
                own = (await session.execute(select(func.count()).select_from(decisions)
                    .where(decisions.c.tenant_id == tenant_id))).scalar_one()
                foreign = (await session.execute(select(func.count()).select_from(decisions)
                    .where(decisions.c.tenant_id == tenant_id,
                           decisions.c.space_id != space_id))).scalar_one()
                own_observations = (await session.execute(select(func.count()).select_from(observations)
                    .join(decisions, decisions.c.receipt_id == observations.c.receipt_id)
                    .where(decisions.c.tenant_id == tenant_id))).scalar_one()
                foreign_observations = (await session.execute(select(func.count()).select_from(observations)
                    .join(decisions, decisions.c.receipt_id == observations.c.receipt_id)
                    .where(decisions.c.tenant_id == tenant_id,
                           decisions.c.space_id != space_id))).scalar_one()
                assert (own, foreign, own_observations, foreign_observations) == (10, 0, 1, 0)
        foreign_gate = await client.get(f"/v1/spaces/{owners[0][2]}/gate",
            headers={"Authorization": "Bearer " + owners[1][1]})
        assert foreign_gate.status_code == 404


@pytest.mark.asyncio
async def test_sec2_revoked_key_stops_mid_stream(security_db: tuple[str, str, str]) -> None:
    async with _service(security_db) as (client, store, _):
        _, _, pepper = security_db
        tenant_id, owner = await _tenant(store, pepper)
        space_id = await _space(client, owner)
        scorer = secrets.token_urlsafe(32)
        key_id = await store.create_key(tenant_id, hash_key(scorer, pepper), "scorer")
        clock = asyncio.get_running_loop()
        started = clock.time()
        before: list[httpx.Response] = []
        for second in range(5):
            before.extend(await asyncio.gather(*(
                _score(client, scorer, space_id, second * 10 + index) for index in range(10))))
            await asyncio.sleep(max(0.0, started + second + 1 - clock.time()))
        assert len(before) == 50 and all(response.status_code == 201 for response in before)
        revoked = await client.delete(f"/v1/tenants/{tenant_id}/keys/{key_id}",
            headers={"Authorization": "Bearer " + owner})
        assert revoked.status_code == 204, revoked.text
        async with store.sessions() as session:
            count_at_revoke = (await session.execute(select(func.count()).select_from(decisions)
                .where(decisions.c.tenant_id == tenant_id))).scalar_one()
        after: list[httpx.Response] = []
        for second in range(5):
            after.extend(await asyncio.gather(*(
                _score(client, scorer, space_id, 50 + second * 10 + index)
                for index in range(10))))
            await asyncio.sleep(max(0.0, started + 5 + second + 1 - clock.time()))
        assert len(after) == 50 and all(response.status_code == 401 for response in after)
        owner_score = await _score(client, owner, space_id, 101)
        assert owner_score.status_code == 201, owner_score.text
        async with store.sessions() as session:
            final_count = (await session.execute(select(func.count()).select_from(decisions)
                .where(decisions.c.tenant_id == tenant_id))).scalar_one()
        assert count_at_revoke == 50 and final_count == 51


@pytest.mark.asyncio
async def test_sec3_shared_tenant_rate_limit_and_next_window(security_db: tuple[str, str, str],
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    async with _service(security_db) as (client, store, _):
        _, _, pepper = security_db
        tenant_id, key = await _tenant(store, pepper)
        other_key = secrets.token_urlsafe(32)
        await store.create_key(tenant_id, hash_key(other_key, pepper), "scorer")
        fixed = datetime.now(timezone.utc).replace(second=10, microsecond=0)
        current = [fixed]

        class Clock:
            @staticmethod
            def now(tz: tzinfo | None = None) -> datetime:
                return current[0] if tz is not None else current[0].replace(tzinfo=None)

        monkeypatch.setattr(auth_middleware, "datetime", Clock)
        keys = (key, other_key)
        responses = [await client.get("/v1/spaces", headers={"Authorization": "Bearer " + keys[i % 2]})
                     for i in range(100)]
        assert all(response.status_code == 200 for response in responses[:60])
        assert all(response.status_code == 429 for response in responses[60:])
        retry = [int(response.headers["Retry-After"]) for response in responses[60:]]
        assert all(seconds > 0 for seconds in retry)
        _, independent_key = await _tenant(store, pepper)
        independent = await client.get("/v1/spaces", headers={"Authorization": "Bearer " + independent_key})
        assert independent.status_code == 200
        current[0] += timedelta(seconds=max(retry))
        reset = await client.get("/v1/spaces", headers={"Authorization": "Bearer " + key})
        assert reset.status_code == 200


@pytest.mark.asyncio
async def test_sec4_pii_requests_leave_no_logs_responses_or_rows(
    security_db: tuple[str, str, str], caplog: pytest.LogCaptureFixture,
) -> None:
    patterns = ("john@example.com", "555-123-4567", "123-45-6789", "4111111111111111")
    for pattern in patterns:
        assert validate_no_pii({"reference_tags": [pattern]})
    started = time()
    async with _service(security_db) as (client, store, _):
        _, _, pepper = security_db
        # Score commits serialize each tenant's audit chain. Independent tenants let
        # this test exercise privacy at volume without benchmarking that write lock.
        workers: list[tuple[str, str, tuple[str, str]]] = []
        for _ in range(10):
            tenant_id, owner = await _tenant(store, pepper)
            space_id = await _space(client, owner)
            keys = (secrets.token_urlsafe(32), secrets.token_urlsafe(32))
            for raw in keys:
                await store.create_key(tenant_id, hash_key(raw, pepper), "scorer")
            workers.append((tenant_id, space_id, keys))
        async with store.sessions.begin() as session:
            await session.execute(monthly_usage.update()
                                  .where(monthly_usage.c.tenant_id.in_([w[0] for w in workers]))
                                  .values(plan="business"))

        async def exercise(start: int, tenant_id: str, space_id: str,
                           keys: tuple[str, str]) -> set[tuple[str, str]]:
            accepted = set()
            for i in range(start, start + 100):
                tags = [patterns[(i // 10) % len(patterns)]] if i % 10 == 0 else None
                response = await _score(client, keys[(i + i // 10) % 2], space_id, i, tags)
                assert response.status_code == (422 if tags else 201), response.text
                for pattern in patterns:
                    assert pattern not in response.text
                if tags is None:
                    accepted.add((tenant_id, response.json()["receipt_id"]))
            assert len(accepted) == 90
            return accepted

        receipts = await asyncio.gather(*(exercise(i * 100, *worker) for i, worker in enumerate(workers)))
        async with store.sessions() as session:
            rows = (await session.execute(select(decisions.c.tenant_id, decisions.c.receipt_id,
                decisions.c.reference_id, decisions.c.reference_tags, decisions.c.score_response))).all()
        assert len(rows) == 900
        assert {(row.tenant_id, row.receipt_id) for row in rows} == set().union(*receipts)
        stored = " ".join(map(str, rows))
        emitted = " ".join(record.getMessage() for record in caplog.records)
        log_paths = [*Path(tempfile.gettempdir()).glob("jm_*.log"),
                     *Path("jm_hosted").rglob("*.log")]
        logs = " ".join(path.read_text(encoding="utf-8", errors="replace") for path in log_paths
                        if path.stat().st_mtime >= started)
        for pattern in patterns:
            assert pattern not in stored
            assert pattern not in emitted
            assert pattern not in logs
