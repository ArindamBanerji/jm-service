"""Exercise the dormant 027 hooks at their real database transaction boundaries."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any, Protocol
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException, Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event as sql_event
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from jm_hosted.db.models import decisions, entities, entity_links, observations, spaces, tenants
from jm_hosted.propagation import engine, worker
from jm_hosted.propagation.router import RuleWrite, build_router, install
from jm_hosted.auth import tenant_id
from jm_hosted.propagation.rules import Rule
from jm_hosted.propagation.schema_027 import effects, rules, work
from jm_hosted.propagation.worker import claim, process
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.storage.entity_dream import DreamLeaseLost
from jm_hosted.storage.postgres import PostgresStore

if not TYPE_CHECKING:
    from tests.test_concurrency import pg_schema  # shared private PostgreSQL schema fixture


class PgStoreFactory(Protocol):
    def store(self) -> PostgresStore: ...


FIELDS = {"project": {"value"}, "person": {"derived"}}


def uid() -> str:
    return str(uuid4())


class Graph:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions
        self.tenant, self.space, self.root, self.receipt, self.event = (uid() for _ in range(5))

    async def entity(self, s: AsyncSession, kind: str, ident: str, **state: Any) -> None:
        await s.execute(
            insert(entities).values(
                id=ident,
                tenant_id=self.tenant,
                space_id=self.space,
                entity_type=kind,
                display_name=kind,
                state=seal(state, self.tenant, "entity.state"),
            )
        )

    async def edge(self, s: AsyncSession, start: str, end: str) -> str:
        ident = uid()
        await s.execute(
            insert(entity_links).values(
                id=ident,
                tenant_id=self.tenant,
                source_entity_id=start,
                target_entity_id=end,
                link_type="member",
            )
        )
        return ident

    async def seed(self, s: AsyncSession, n: int, **config: Any) -> list[str]:
        await s.execute(insert(tenants).values(id=self.tenant, email=self.tenant + "@example.test"))
        await s.execute(
            insert(spaces).values(
                id=self.space,
                tenant_id=self.tenant,
                name="test",
                config={},
                shape=[1, 1, 1],
                tensor=[0.5],
                tensor_cold=[0.5],
                engine_version="test",
            )
        )
        await self.entity(s, "project", self.root, value=7)
        ids = [uid() for _ in range(n)]
        for ident in ids:
            await self.entity(s, "person", ident)
            await self.edge(s, self.root, ident)
        now = datetime.now(timezone.utc)
        await s.execute(
            insert(decisions).values(
                receipt_id=self.receipt,
                tenant_id=self.tenant,
                space_id=self.space,
                request_key=uid(),
                request_hash="test",
                mac_key_version=1,
                reference_id="case",
                reference_tags=[],
                category="routine",
                factors=[0.5],
                entity_id=self.root,
                tenant_zdr=False,
                action="do",
                cold_action="do",
                score_response={},
                revision=0,
                scored_at=now,
            )
        )
        await s.execute(
            insert(observations).values(
                id=self.event,
                receipt_id=self.receipt,
                evidence_id="final",
                evidence_hash="test",
                observed_at=now,
                verified_at=now,
                oracle_version="1",
                verdict="CONFIRM",
                executed_action="do",
                resolved_action="do",
                response={},
            )
        )
        definition = dict(
            trigger_entity_type="project",
            trigger_field="value",
            direction="out",
            target_relationship="member",
            target_type="person",
            target_field="derived",
            rule_type="copy",
            overflow="first_n",
        )
        definition.update(config)
        await install(
            s, self.tenant, self.space, "owner", RuleWrite(definition=Rule.model_validate(definition)), FIELDS
        )
        return ids

    async def final(self, s: AsyncSession, **kw: Any) -> str:
        kw.setdefault("estimated_ms", 10)
        return await engine.on_final(
            s, self.tenant, self.space, self.receipt, self.event, {"value": 1}, FIELDS, **kw
        )

    async def drain(self) -> None:
        for _ in range(12):
            async with self.sessions.begin() as s:
                lease = await claim(s, "dream-test")
            if lease is None:
                return
            async with self.sessions.begin() as s:
                await process(s, *lease, FIELDS)
        pytest.fail("worker failed to drain bounded chain")


@pytest_asyncio.fixture
async def graph(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Graph]:
    url = "sqlite:///" + (tmp_path / "branch.db").as_posix()
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("ZDR_MASTER_KEY", "x" * 32)
    command.upgrade(Config("alembic.ini"), "027_jm_v3_propagation")
    db = create_async_engine(url.replace("sqlite:", "sqlite+aiosqlite:"))
    try:
        yield Graph(async_sessionmaker(db))
    finally:
        await db.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "size,initial,count,overflow",
    [
        (0, "completed", 0, False),
        (4, "completed", 4, False),
        (5, "queued", 5, False),
        (10, "queued", 10, False),
        (11, "queued", 10, True),
    ],
)
async def test_fanout(graph: Graph, size: int, initial: str, count: int, overflow: bool) -> None:
    async with graph.sessions.begin() as s:
        await graph.seed(s, size)
        assert await graph.final(s) == initial
        assert await graph.final(s) == initial
        assert await s.scalar(select(work.c.overflow)) == overflow
    await graph.drain()
    async with graph.sessions.begin() as s:
        assert await s.scalar(select(work.c.status)) == "completed"
        assert (
            await s.scalar(select(func.count()).select_from(effects).where(effects.c.status == "applied"))
            == count
        )
        states = (await s.scalars(select(entities.c.state).where(entities.c.entity_type == "person"))).all()
        assert (
            sum(open_sealed(st, graph.tenant, "entity.state").get("derived") == 7 for st in states) == count
        )


@pytest.mark.asyncio
async def test_reject_overflow(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        await graph.seed(s, 11, overflow="reject_on_overflow")
        assert await graph.final(s) == "completed"
        assert await s.scalar(select(work.c.overflow))
        assert await s.scalar(select(func.count()).select_from(effects)) == 0


@pytest.mark.asyncio
async def test_pinned_edge_and_source(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        ids = await graph.seed(s, 5)
        assert await graph.final(s) == "queued"
        await s.execute(delete(entity_links).where(entity_links.c.target_entity_id == ids[0]))
        await graph.edge(s, graph.root, ids[0])
        await s.execute(
            update(entities)
            .where(entities.c.id == graph.root)
            .values(state=seal({"value": 14}, graph.tenant, "entity.state"), revision=2)
        )
    await graph.drain()
    async with graph.sessions.begin() as s:
        assert await s.scalar(select(effects.c.status).where(effects.c.target == ids[0])) == "stale_edge"
        st = await s.scalar(select(entities.c.state).where(entities.c.id == ids[1]))
        assert open_sealed(st, graph.tenant, "entity.state") == {"derived": 7}


@pytest.mark.asyncio
async def test_lease_fencing_and_replay(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        await graph.seed(s, 5)
        await graph.final(s)
        lease = await claim(s, "first")
        assert lease and await claim(s, "second") is None
    async with graph.sessions.begin() as s:
        with pytest.raises(DreamLeaseLost):
            await process(s, graph.event, uid(), FIELDS)
        await process(s, *lease, FIELDS)
        with pytest.raises(DreamLeaseLost):
            await process(s, *lease, FIELDS)
        assert await graph.final(s) == "completed"


@pytest.mark.asyncio
async def test_verify_savepoint_fallback(graph: Graph, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail(s: AsyncSession, *_: Any) -> None:
        await s.execute(update(effects).values(status="partial"))
        raise OperationalError("synthetic", {}, RuntimeError())

    async with graph.sessions.begin() as s:
        await graph.seed(s, 1)
        with monkeypatch.context() as m:
            m.setattr(engine, "apply_page", fail)
            assert await graph.final(s) == "queued"
        assert await s.scalar(select(effects.c.status)) == "pending"
    await graph.drain()


@pytest.mark.asyncio
async def test_verification_rollback(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        await graph.seed(s, 4)
        with pytest.raises(RuntimeError):
            async with s.begin_nested():
                assert await graph.final(s) == "completed"
                raise RuntimeError("caller failed")
        assert await s.scalar(select(func.count()).select_from(work)) == 0
        assert await s.scalar(select(func.max(entities.c.revision))) == 1


@pytest.mark.asyncio
async def test_scope_and_provisional(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        await graph.seed(s, 1)
        assert (
            await engine.on_final(s, uid(), graph.space, graph.receipt, graph.event, {"value": 1}, FIELDS)
            == "ineligible"
        )
        await s.execute(update(observations).values(verdict="NO_LABEL", resolved_action=None))
        assert await graph.final(s) == "ineligible"
        assert await s.scalar(select(func.count()).select_from(work)) == 0


@pytest.mark.asyncio
async def test_revoked_and_field_grant(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        await graph.seed(s, 5)
        rule = engine.decode_rule((await s.execute(select(rules))).mappings().one())
        with pytest.raises(HTTPException) as denied:
            await install(s, graph.tenant, graph.space, "owner", RuleWrite(definition=rule), {})
        assert denied.value.status_code == 403
        await graph.final(s)
        await s.execute(update(rules).values(enabled=False))
    await graph.drain()
    async with graph.sessions.begin() as s:
        assert set(await s.scalars(select(effects.c.status))) == {"revoked"}


@pytest.mark.asyncio
async def test_cycle_and_diamond(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        ids = await graph.seed(s, 2)
        shared = uid()
        await graph.entity(s, "project", shared)
        for ident in ids:
            await graph.edge(s, shared, ident)
        reverse = Rule(
            trigger_entity_type="person",
            trigger_field="derived",
            direction="in",
            target_relationship="member",
            target_type="project",
            target_field="value",
            rule_type="copy",
            overflow="first_n",
        )
        await install(s, graph.tenant, graph.space, "owner", RuleWrite(definition=reverse), FIELDS)
        assert await graph.final(s) == "queued"
    await graph.drain()
    async with graph.sessions.begin() as s:
        pairs = (await s.execute(select(effects.c.target, effects.c.status))).all()
        assert (graph.root, "cycle_or_diamond") in pairs
        assert pairs.count((shared, "applied")) == 1
        assert await s.scalar(select(func.max(effects.c.depth))) <= 3


@pytest.mark.asyncio
async def test_retract_and_restore_replay(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        await graph.seed(s, 2, rule_type="aggregate", reducer="mean", empty=0)
        await graph.final(s)
        with pytest.raises(ValueError, match="barrier"):
            await engine.retract(s, graph.tenant, graph.space, graph.root)
        await s.execute(
            text("INSERT INTO entity_erasure_barriers VALUES (:space,:subject,CURRENT_TIMESTAMP)"),
            {"space": graph.space, "subject": graph.root},
        )
        assert await engine.retract(s, graph.tenant, graph.space, graph.root) == 1
        assert await engine.retract(s, graph.tenant, graph.space, graph.root) == 0
        states = await s.scalars(select(entities.c.state).where(entities.c.entity_type == "person"))
        assert all(open_sealed(st, graph.tenant, "entity.state") == {"derived": 0} for st in states)
        assert await graph.final(s) == "ineligible"


@pytest.mark.asyncio
async def test_independent_effects_and_selective_retraction(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        ids = await graph.seed(s, 2, rule_type="increment", delta=2)
        rule = engine.decode_rule((await s.execute(select(rules))).mappings().one())
        await install(s, graph.tenant, graph.space, "owner", RuleWrite(definition=rule), FIELDS)
        assert await graph.final(s) == "completed"
        await s.execute(
            text("INSERT INTO entity_erasure_barriers VALUES (:space,:subject,CURRENT_TIMESTAMP)"),
            {"space": graph.space, "subject": ids[0]},
        )
        # Roll the first purge back to model replay against the pre-erasure product.
        for restore in (True, False):
            nested = await s.begin_nested()
            assert await engine.retract(s, graph.tenant, graph.space, ids[0]) == 1
            assert await s.scalar(select(func.count()).select_from(effects)) == 2
            st = await s.scalar(select(entities.c.state).where(entities.c.id == ids[1]))
            assert open_sealed(st, graph.tenant, "entity.state") == {"derived": 4}
            if restore:
                await nested.rollback()
            else:
                await nested.commit()
        assert await engine.retract(s, graph.tenant, graph.space, ids[0]) == 0


@pytest.mark.asyncio
async def test_whole_chain_effect_budget(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        await graph.seed(s, 10, rule_type="increment", delta=1)
        rule = engine.decode_rule((await s.execute(select(rules))).mappings().one())
        for _ in range(10):
            await install(s, graph.tenant, graph.space, "owner", RuleWrite(definition=rule), FIELDS)
        assert await graph.final(s) == "queued"
        assert await s.scalar(select(func.count()).select_from(effects)) == 100
        assert await s.scalar(select(work.c.overflow))
    await graph.drain()
    async with graph.sessions.begin() as s:
        assert await s.scalar(select(work.c.cursor)) == 100
        assert (
            await s.scalar(select(func.count()).select_from(effects).where(effects.c.status == "applied"))
            == 100
        )


@pytest.mark.asyncio
async def test_postgres_cost_probe(pg_schema: PgStoreFactory) -> None:
    store = pg_schema.store()
    trips = 0
    lock_started = 0.0
    locks_ms = 0.0
    first_lock = 0.0
    returned_rows = 0
    peak_connections = 0

    def before(conn: Any, cursor: Any, stmt: str, *args: Any) -> None:
        nonlocal trips, lock_started, first_lock, peak_connections
        trips += 1
        peak_connections = max(peak_connections, getattr(store.engine.sync_engine.pool, "checkedout")())
        if "FOR UPDATE" in stmt or "advisory_xact_lock" in stmt:
            lock_started = perf_counter()
            first_lock = first_lock or lock_started

    def after(conn: Any, cursor: Any, *args: Any) -> None:
        nonlocal lock_started, locks_ms, returned_rows
        returned_rows += max(0, cursor.rowcount)
        if lock_started:
            locks_ms += (perf_counter() - lock_started) * 1000
            lock_started = 0.0

    sql_event.listen(store.engine.sync_engine, "before_cursor_execute", before)
    sql_event.listen(store.engine.sync_engine, "after_cursor_execute", after)
    try:
        for size in (0, 1, 4, 5, 10):
            graph = Graph(store.sessions)
            async with store.sessions.begin() as s:
                await graph.seed(s, size)
            trips, locks_ms, first_lock, returned_rows, peak_connections = 0, 0.0, 0.0, 0, 0
            started = perf_counter()
            async with store.sessions.begin() as s:
                status = await graph.final(s)
                before_commit = perf_counter()
            elapsed = (perf_counter() - started) * 1000
            print(
                f"targets={size} status={status} foreground_sql={trips} hook_commit_ms={elapsed:.1f} lock_sql_ms={locks_ms:.1f} "
                f"lock_through_commit_upper_ms={(perf_counter()-first_lock)*1000:.1f} "
                f"commit_ms={(perf_counter()-before_commit)*1000:.1f} driver_rows={returned_rows} peak_pool={peak_connections}"
            )
            assert status == ("queued" if size >= 5 else "completed")
            await graph.drain()
            async with store.sessions.begin() as s:
                assert await s.scalar(select(work.c.status).where(work.c.id == graph.event)) == "completed"
    finally:
        await store.engine.dispose()


@pytest.mark.asyncio
async def test_unqualified_sync_budget_defers(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        await graph.seed(s, 1)
        assert await graph.final(s, estimated_ms=None) == "queued"
        assert await s.scalar(select(effects.c.status)) == "pending"
    await graph.drain()


def test_migration_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy import create_engine, inspect

    url = "sqlite:///" + (tmp_path / "migration.db").as_posix()
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config("alembic.ini")
    db = create_engine(url)
    names = {"propagation_rules", "propagation_work", "propagation_effects", "propagation_cells"}
    try:
        command.upgrade(cfg, "027_jm_v3_propagation")
        assert names <= set(inspect(db).get_table_names())
        command.downgrade(cfg, "026_entity_dependencies")
        assert names.isdisjoint(inspect(db).get_table_names())
        command.upgrade(cfg, "027_jm_v3_propagation")
        assert names <= set(inspect(db).get_table_names())
    finally:
        db.dispose()


@pytest.mark.asyncio
async def test_backoff_terminal_replay(graph: Graph, monkeypatch: pytest.MonkeyPatch) -> None:
    async with graph.sessions.begin() as s:
        await graph.seed(s, 5)
        await graph.final(s)

    async def timeout(*args: Any) -> None:
        raise OperationalError("synthetic", {}, RuntimeError("retry"))

    with monkeypatch.context() as m:
        m.setattr(worker, "apply_page", timeout)
        for attempt in range(1, 6):
            async with graph.sessions.begin() as s:
                await s.execute(update(work).values(due_at=datetime.now(timezone.utc)))
                lease = await claim(s, "test")
                assert lease
                await process(s, *lease, FIELDS)
                assert await s.scalar(select(work.c.attempts)) == attempt
                assert await s.scalar(select(work.c.status)) == ("failed" if attempt == 5 else "queued")
    async with graph.sessions.begin() as s:
        assert not await worker.replay_failed(s, uid(), graph.space, graph.event)
        assert await worker.replay_failed(s, graph.tenant, graph.space, graph.event)
    await graph.drain()
    async with graph.sessions.begin() as s:
        assert (
            await s.scalar(select(func.count()).select_from(effects).where(effects.c.status == "applied"))
            == 5
        )


@pytest.mark.asyncio
async def test_owner_rules_paging_and_retirement(graph: Graph) -> None:
    async with graph.sessions.begin() as s:
        await graph.seed(s, 0)
        definition = engine.decode_rule((await s.execute(select(rules))).mappings().one()).model_dump()
    app = FastAPI()
    app.state.store = SimpleNamespace(space_write=lambda tenant: graph.sessions.begin())

    async def principal(request: Request) -> str:
        request.state.key_role = request.headers.get("role", "owner")
        request.state.key_id = "owner-test"
        return graph.tenant

    app.dependency_overrides[tenant_id] = principal
    app.include_router(build_router(lambda request, tenant, space: FIELDS), prefix="/v1")
    path = f"/v1/spaces/{graph.space}/propagation-rules"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (
            await client.post(path, json={"definition": definition}, headers={"role": "scorer"})
        ).status_code == 403
        created = await client.post(path, json={"definition": definition})
        assert created.status_code == 201
        ident = created.json()["id"]
        assert (await client.post(path, json={"definition": definition, "id": ident})).status_code == 409
        first = (await client.get(path, params={"limit": 1})).json()
        cursor = first["next_cursor"]
        second = (await client.get(path, params={"limit": 1, "cursor": cursor})).json()
        assert first["items"][0]["id"] != second["items"][0]["id"] and second["next_cursor"] is None
        assert (await client.get(path, params={"cursor": cursor, "enabled": "true"})).status_code == 422
        for _ in range(2):
            assert (await client.delete(f"{path}/{ident}")).status_code == 204
