"""Real PostgreSQL transaction races through the hosted storage and flows."""
from __future__ import annotations

import asyncio
from collections.abc import Iterator, Mapping
from typing import Any
import os
from time import perf_counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException, Request
from sqlalchemy import create_engine, event, func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import make_url
from sqlalchemy.pool import QueuePool
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.db.models import decisions, ledger_events, meter_outbox, monthly_usage, observations
from jm_hosted.models import Reference, ScoreIn, SpaceCreate, VerifyIn
from jm_hosted.scoring.oracle import EvidenceState, TrustedEvidence
from jm_hosted.storage import flows
from jm_hosted.config import Settings
from jm_hosted.regime.detector import RegimeDetector
from jm_hosted.regime.qualification import QualificationEngine
from jm_hosted.storage.postgres import PostgresStore

pytestmark = pytest.mark.timeout(30)


def required_row(row: Mapping[str, Any] | None) -> Mapping[str, Any]:
    assert row is not None
    return row


@dataclass(frozen=True)
class PgSchema:
    url: str
    schema: str

    def store(self) -> PostgresStore:
        engine = create_async_engine(self.url, connect_args={"server_settings": {"search_path": self.schema}})
        assert engine.dialect.name == "postgresql"
        return PostgresStore(self.url, engine=engine)


@pytest.fixture(scope="module")
def pg_schema() -> Iterator[PgSchema]:
    raw = os.environ.get("JM_TEST_POSTGRES_URL") or os.environ.get("DLJ_DATABASE_URL")
    if not raw:
        pytest.skip("Set JM_TEST_POSTGRES_URL or DLJ_DATABASE_URL to a PostgreSQL test database")
    base = make_url(raw)
    if base.get_backend_name() != "postgresql":
        pytest.skip("Concurrency tests require PostgreSQL")
    schema = "jm_concurrency_test_" + uuid4().hex
    admin = create_engine(base.set(drivername="postgresql+psycopg2"))
    try:
        with admin.connect():
            pass
    except SQLAlchemyError:
        admin.dispose()
        pytest.skip("Concurrency tests require reachable PostgreSQL test database")
    scoped = admin.url.update_query_dict({"options": f"-csearch_path={schema}"})
    prior = os.environ.get("DATABASE_URL")
    try:
        with admin.begin() as connection:
            connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
        os.environ["DATABASE_URL"] = scoped.render_as_string(hide_password=False)
        command.upgrade(Config("alembic.ini"), "head")
        yield PgSchema(base.set(drivername="postgresql+asyncpg").render_as_string(hide_password=False), schema)
    finally:
        if prior is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prior
        with admin.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        admin.dispose()


@pytest.fixture(autouse=True)
def flow_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZDR_MASTER_KEY", "x" * 32)


def _request() -> Request:
    app = SimpleNamespace(state=SimpleNamespace(
        settings=Settings(), evidence={}, regime_detector=RegimeDetector(),
        qualification_engine=QualificationEngine(), regime_closed=set(), regime_notifications=[],
        drift_detectors={},
    ))
    return Request({"type": "http", "app": app, "headers": []})


def _config(name: str | None = None) -> SpaceCreate:
    return SpaceCreate(name=name or str(uuid4()), categories=["routine"],
                       actions=["do", "wait"], factors=["age"], oracle_policy="fixture")


async def _setup(store: PostgresStore, *, paid: bool = False, zdr: bool = False,
                 spaces_count: int = 1) -> tuple[str, list[UUID]]:
    tenant = await store.provision_tenant(f"{uuid4()}@example.test", zdr, str(uuid4()))
    if paid:
        month = datetime.now(timezone.utc).date().replace(day=1)
        async with store.sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tenant,
                monthly_usage.c.month == month).values(plan="pro"))
    created = [(await flows.create_space(store, tenant, _config(), _request())).id
               for _ in range(spaces_count)]
    return tenant, created


def _input(reference: str | None = None, age: float = 0.5) -> ScoreIn:
    return ScoreIn(reference=Reference(reference_id=reference or "case_" + uuid4().hex),
                   category="routine", factors={"age": age})


async def _score(store: PostgresStore, tenant: str, space: UUID, payload: ScoreIn | None = None,
                 key: UUID | None = None, request: Request | None = None):
    return await flows.score(store, tenant, space, payload or _input(), key or uuid4(), request or _request())


async def _race(*jobs):
    start = asyncio.Event()

    async def contender(job):
        await start.wait()
        return await job()

    tasks = [asyncio.create_task(contender(job)) for job in jobs]
    start.set()
    return await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 30)


async def _count(store: PostgresStore, table, *where) -> int:
    async with store.sessions() as session:
        return int((await session.execute(select(func.count()).select_from(table).where(*where))).scalar_one())


async def _tenant_observations(store: PostgresStore, tenant: str) -> int:
    async with store.sessions() as session:
        return int((await session.execute(select(func.count()).select_from(observations)
            .join(decisions, decisions.c.receipt_id == observations.c.receipt_id)
            .where(decisions.c.tenant_id == tenant))).scalar_one())


async def _verification(store: PostgresStore, tenant: str, space: UUID, receipt: UUID,
                        *, evidence_id: str | None = None, state: EvidenceState = "success",
                        action: str | None = None) -> tuple[VerifyIn, Request]:
    row = await store.decision(tenant, str(receipt))
    assert row is not None
    chosen = action or row["action"]
    observed = datetime.now(timezone.utc)
    evidence_id = evidence_id or "evidence_" + uuid4().hex
    payload = VerifyIn(receipt_id=receipt, evidence_id=evidence_id,
                       observed_at=observed, executed_action=chosen)
    request = _request()
    request.app.state.evidence[(tenant, receipt, evidence_id)] = TrustedEvidence(
        tenant, receipt, row["reference_id"], evidence_id, observed, state,
        chosen if state == "success" else None)
    return payload, request


async def _verify(store: PostgresStore, tenant: str, space: UUID, payload: VerifyIn, request: Request):
    return await flows.verify(store, tenant, space, payload, request)


@pytest.mark.asyncio
async def test_c2_same_key_replays_once(pg_schema: PgSchema) -> None:
    store = pg_schema.store()
    try:
        tenant, (space,) = await _setup(store, paid=True)
        payload, key = _input(), uuid4()
        requests = [_request() for _ in range(10)]
        results = await _race(*(lambda request=request: _score(store, tenant, space, payload, key, request)
                                for request in requests))
        assert all(not isinstance(result, BaseException) for result in results), results
        assert len({result.receipt_id for result in results}) == 1
        assert sum(bool(getattr(request.state, "replay", False)) for request in requests) == 9
        assert await _count(store, decisions, decisions.c.tenant_id == tenant) == 1
        assert await _count(store, meter_outbox, meter_outbox.c.tenant_id == tenant) == 0
        assert required_row(await store.usage(tenant, datetime.now(timezone.utc).date().replace(day=1)))["scored"] == 1
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_c3_same_key_conflicting_payload(pg_schema: PgSchema) -> None:
    store = pg_schema.store()
    try:
        tenant, (space,) = await _setup(store, paid=True)
        key = uuid4()
        results = await _race(*(lambda index=index: _score(store, tenant, space,
                                  _input(f"case_{index}", 0.1 * index), key)
                                for index in range(5)))
        assert sum(not isinstance(result, BaseException) for result in results) == 1, results
        assert sum(isinstance(result, HTTPException) and result.status_code == 409 for result in results) == 4, results
        assert await _count(store, decisions, decisions.c.tenant_id == tenant) == 1
        assert await _count(store, meter_outbox, meter_outbox.c.tenant_id == tenant) == 0
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_c1_fifty_distinct_scores_same_space(pg_schema: PgSchema) -> None:
    store = pg_schema.store()
    try:
        tenant, (space,) = await _setup(store, paid=True)
        results = await _race(*(lambda: _score(store, tenant, space) for _ in range(50)))
        assert all(not isinstance(result, BaseException) for result in results), results
        assert len({result.receipt_id for result in results}) == 50
        assert await _count(store, decisions, decisions.c.tenant_id == tenant) == 50
        assert await _count(store, meter_outbox, meter_outbox.c.tenant_id == tenant) == 0
        assert await _count(store, ledger_events, ledger_events.c.space_id == str(space)) == 50
        assert required_row(await store.usage(tenant, datetime.now(timezone.utc).date().replace(day=1)))["scored"] == 50
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_c4_concurrent_final_verifications_preserve_revision(pg_schema: PgSchema) -> None:
    store = pg_schema.store()
    try:
        tenant, (space,) = await _setup(store)
        # The conservation gate does not admit learning before 20 final labels.
        for _ in range(20):
            scored = await _score(store, tenant, space)
            payload, request = await _verification(store, tenant, space, scored.receipt_id)
            result = await _verify(store, tenant, space, payload, request)
            assert result.verdict == "CONFIRM"
        before = required_row(await store.space(tenant, str(space)))["revision"]
        scored = [await _score(store, tenant, space) for _ in range(10)]
        prepared = [await _verification(store, tenant, space, item.receipt_id) for item in scored]
        results = await _race(*(lambda payload=payload, request=request:
                                _verify(store, tenant, space, payload, request)
                                for payload, request in prepared))
        assert all(not isinstance(result, BaseException) for result in results), results
        after = required_row(await store.space(tenant, str(space)))["revision"]
        assert all(result.learned for result in results)
        assert after - before == 10
        assert await _tenant_observations(store, tenant) == 30
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_c5_concurrent_identical_evidence_replays_once(pg_schema: PgSchema) -> None:
    store = pg_schema.store()
    try:
        tenant, (space,) = await _setup(store)
        scored = await _score(store, tenant, space)
        payload, request = await _verification(store, tenant, space, scored.receipt_id)
        results = await _race(*(lambda: _verify(store, tenant, space, payload, request) for _ in range(5)))
        assert all(not isinstance(result, BaseException) for result in results), results
        assert all(result == results[0] for result in results)
        assert await _count(store, observations, observations.c.receipt_id == str(scored.receipt_id)) == 1
        assert required_row(await store.usage(tenant, datetime.now(timezone.utc).date().replace(day=1)))["verified"] == 1
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_c6_score_finishes_while_verify_is_held(pg_schema: PgSchema,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    store = pg_schema.store()
    release = asyncio.Event()
    try:
        tenant, (space,) = await _setup(store)
        scored = await _score(store, tenant, space)
        payload, request = await _verification(store, tenant, space, scored.receipt_id)
        entered = asyncio.Event()
        original_append = flows.audit_append

        async def paused_append(session, tenant_id, operation, **kwargs):
            if operation == "VERIFY":
                entered.set()
                await release.wait()
            return await original_append(session, tenant_id, operation, **kwargs)

        monkeypatch.setattr(flows, "audit_append", paused_append)
        verify_task = asyncio.create_task(_verify(store, tenant, space, payload, request))
        await asyncio.wait_for(entered.wait(), 10)
        score_tasks = [asyncio.create_task(_score(store, tenant, space)) for _ in range(10)]
        scores_future = asyncio.gather(*score_tasks)
        start = perf_counter()
        try:
            await asyncio.wait_for(asyncio.shield(scores_future), 2)
            completed_before_release = True
        except asyncio.TimeoutError:
            completed_before_release = False
        finally:
            elapsed = perf_counter() - start
            release.set()
        verified, later_scores = await asyncio.wait_for(asyncio.gather(verify_task, scores_future), 15)
        assert verified.verdict == "CONFIRM"
        assert len({item.receipt_id for item in later_scores}) == 10
        assert await _count(store, decisions, decisions.c.tenant_id == tenant) == 11
        assert completed_before_release, f"H1: ten scores waited for verify's tenant lock ({elapsed:.2f}s)"
    finally:
        release.set()
        await store.close()


@pytest.mark.asyncio
async def test_c7_first_of_month_score_creates_usage(pg_schema: PgSchema) -> None:
    store = pg_schema.store()
    try:
        tenant, (space,) = await _setup(store, paid=True)
        month = datetime.now(timezone.utc).date().replace(day=1)
        prior_month = (month - timedelta(days=1)).replace(day=1)
        async with store.sessions.begin() as session:
            await session.execute(monthly_usage.insert().values(tenant_id=tenant, month=prior_month,
                plan="pro", scored=0, verified=0, unit_usd=0))
            await session.execute(monthly_usage.delete().where(monthly_usage.c.tenant_id == tenant,
                                                               monthly_usage.c.month == month))
        assert await store.usage(tenant, month) is None
        scored = await _score(store, tenant, space)
        assert scored.receipt_id
        assert required_row(await store.usage(tenant, month))["scored"] == 1
        assert await _count(store, monthly_usage, monthly_usage.c.tenant_id == tenant,
                            monthly_usage.c.month == month) == 1
        assert await _count(store, meter_outbox, meter_outbox.c.tenant_id == tenant) == 0
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_c8_ten_first_of_month_scores_one_usage_row(pg_schema: PgSchema) -> None:
    store = pg_schema.store()
    try:
        tenant, (space,) = await _setup(store, paid=True)
        month = datetime.now(timezone.utc).date().replace(day=1)
        prior_month = (month - timedelta(days=1)).replace(day=1)
        async with store.sessions.begin() as session:
            await session.execute(monthly_usage.insert().values(tenant_id=tenant, month=prior_month,
                plan="pro", scored=0, verified=0, unit_usd=0))
            await session.execute(monthly_usage.delete().where(monthly_usage.c.tenant_id == tenant,
                                                               monthly_usage.c.month == month))
        results = await _race(*(lambda: _score(store, tenant, space) for _ in range(10)))
        assert all(not isinstance(result, BaseException) for result in results), results
        assert len({result.receipt_id for result in results}) == 10
        assert await _count(store, monthly_usage, monthly_usage.c.tenant_id == tenant,
                            monthly_usage.c.month == month) == 1
        assert required_row(await store.usage(tenant, month))["scored"] == 10
        assert await _count(store, meter_outbox, meter_outbox.c.tenant_id == tenant) == 0
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_c9_ninety_verified_then_five_concurrent_verifications(pg_schema: PgSchema) -> None:
    store = pg_schema.store()
    try:
        tenant, (space,) = await _setup(store, paid=True)
        for _ in range(90):
            scored = await _score(store, tenant, space)
            payload, request = await _verification(store, tenant, space, scored.receipt_id)
            assert (await _verify(store, tenant, space, payload, request)).verdict == "CONFIRM"
        scored = [await _score(store, tenant, space) for _ in range(5)]
        prepared = [await _verification(store, tenant, space, item.receipt_id) for item in scored]
        before = required_row(await store.space(tenant, str(space)))["revision"]
        results = await _race(*(lambda payload=payload, request=request:
                                _verify(store, tenant, space, payload, request)
                                for payload, request in prepared))
        assert all(not isinstance(result, BaseException) for result in results), results
        assert len({result.receipt_id for result in results}) == 5
        assert all(result.verdict == "CONFIRM" for result in results)
        gate = await flows.gate(store, tenant, space)
        assert gate.categories[0].verified == 95
        assert gate.categories[0].alpha == pytest.approx(1.0)
        assert all(result.learned for result in results)
        assert required_row(await store.space(tenant, str(space)))["revision"] == before + 5
        assert await _tenant_observations(store, tenant) == 95
        assert await _count(store, ledger_events, ledger_events.c.space_id == str(space)) == 190
    finally:
        await store.close()

def test_c10_cursor_pagination_during_concurrent_scores(pg_schema: PgSchema, monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from jm_hosted.routers.ledger import ledger

    async def run() -> None:
        store = pg_schema.store()
        try:
            monkeypatch.setenv("CURSOR_SIGNING_KEY", "c" * 32)
            tenant, (space,) = await _setup(store, paid=True)
            seeded = await _race(*(lambda: _score(store, tenant, space) for _ in range(100)))
            assert all(not isinstance(result, BaseException) for result in seeded), seeded
            initial_ids = {str(result.receipt_id) for result in seeded}

            async def page(cursor: str | None):
                request = _request()
                request.app.state.store = store
                request.state.key_role = "owner"
                return json.loads((await ledger(space, request, tenant, limit=50, cursor=cursor)).body)

            first = await page(None)
            assert len(first["items"]) == 50
            assert first["next_cursor"] is not None
            added = await _race(*(lambda: _score(store, tenant, space) for _ in range(10)))
            assert all(not isinstance(result, BaseException) for result in added), added

            items = list(first["items"])
            cursor = first["next_cursor"]
            while cursor is not None:
                result = await page(cursor)
                items.extend(result["items"])
                cursor = result["next_cursor"]
            ids = [item["event_id"] for item in items]
            assert len(ids) == len(set(ids)) == 100
            assert set(ids) == initial_ids
            assert all(item["kind"] == "score" for item in items)
            assert await _count(store, ledger_events, ledger_events.c.space_id == str(space)) == 110
        finally:
            await store.close()

    asyncio.run(run())


def test_c11_fifty_scores_with_five_connections(pg_schema: PgSchema) -> None:
    async def run() -> None:
        engine = create_async_engine(pg_schema.url,
            connect_args={"server_settings": {"search_path": pg_schema.schema}},
            pool_size=5, max_overflow=0)
        pool = engine.pool
        assert isinstance(pool, QueuePool)
        peak = 0

        @event.listens_for(engine.sync_engine, "checkout")
        def record_checkout(_dbapi_connection, _connection_record, _connection_proxy) -> None:
            nonlocal peak
            peak = max(peak, pool.checkedout())

        store = PostgresStore(pg_schema.url, engine=engine)
        try:
            tenant, (space,) = await _setup(store, paid=True)
            results = await _race(*(lambda: _score(store, tenant, space) for _ in range(50)))
            assert all(not isinstance(result, BaseException) for result in results), results
            assert len({result.receipt_id for result in results}) == 50
            assert await _count(store, decisions, decisions.c.tenant_id == tenant) == 50
            assert await _count(store, meter_outbox, meter_outbox.c.tenant_id == tenant) == 0
            assert await _count(store, ledger_events, ledger_events.c.space_id == str(space)) == 50
            assert required_row(await store.usage(tenant, datetime.now(timezone.utc).date().replace(day=1)))["scored"] == 50
            assert pool.size() == 5
            assert pool.overflow() == 0
            assert 1 < peak <= 5
            assert pool.checkedout() == 0
        finally:
            await store.close()

    asyncio.run(run())


def test_c12_concurrent_valid_invalid_score_rollback(pg_schema: PgSchema) -> None:
    async def run() -> None:
        store = pg_schema.store()
        try:
            tenant, (space,) = await _setup(store, paid=True)
            valid = [_input()]
            invalid = [ScoreIn(reference=_input().reference, category="routine", factors={"missing": 0.5})]
            jobs = [lambda payload=payload: _score(store, tenant, space, payload)
                    for payload in valid + invalid]
            results = await _race(*jobs)
            successes = [result for result in results if not isinstance(result, BaseException)]
            failures = [result for result in results if isinstance(result, BaseException)]
            assert len(successes) == len(failures) == 1, results
            assert all(isinstance(result, HTTPException) and result.status_code == 422
                       for result in failures), failures
            assert len({result.receipt_id for result in successes}) == 1
            assert await _count(store, decisions, decisions.c.tenant_id == tenant) == 1
            assert await _count(store, meter_outbox, meter_outbox.c.tenant_id == tenant) == 0
            assert await _count(store, ledger_events, ledger_events.c.space_id == str(space)) == 1
            assert required_row(await store.usage(tenant, datetime.now(timezone.utc).date().replace(day=1)))["scored"] == 1
        finally:
            await store.close()

    asyncio.run(run())



@pytest.mark.parametrize("dialect", ["sqlite", "postgresql"])
@pytest.mark.asyncio
async def test_concurrent_creates_share_one_free_slot(dialect, migrated_url, request):
    store = (PostgresStore(migrated_url) if dialect == "sqlite"
             else request.getfixturevalue("pg_schema").store())
    try:
        tenant_id, _ = await _setup(store, spaces_count=0)
        async def create():
            return await flows.create_space(store, tenant_id, _config(), _request())
        results = await _race(create, create)
        assert sum(isinstance(result, HTTPException) and result.status_code == 409
                   for result in results) == 1
        rows = await store.list_spaces(tenant_id)
        assert len(rows) == 1
        assert await store.delete_space(tenant_id, rows[0]["id"])
        assert await create()
    finally:
        await store.close()
