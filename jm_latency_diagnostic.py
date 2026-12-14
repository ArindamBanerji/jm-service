"""Diagnostic-only latency profile for the JM v3 hot paths.

This module instruments imported functions at runtime. It does not add
telemetry or code paths to the hosted service. Run it from the JM repository
root with python jm_latency_diagnostic.py. SQLite is always profiled.
PostgreSQL is profiled when a local qualification URL is configured.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import logging
import json
import os
import sys
import tempfile
import time
import types
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TypeVar, cast
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event as sa_event, func, select, update
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent
HOSTED = ROOT / "hosted"
if str(HOSTED) not in sys.path:
    sys.path.insert(0, str(HOSTED))
if str(HOSTED / "tests") not in sys.path:
    sys.path.insert(0, str(HOSTED / "tests"))

from jm_hosted.config import Settings  # noqa: E402
from jm_hosted.main import create_app  # noqa: E402
from jm_hosted.propagation.schema_027 import effects, work  # noqa: E402
from jm_hosted.propagation.worker import claim, process  # noqa: E402
from jm_hosted.storage.erasure import ErasureJournal  # noqa: E402
from jm_hosted.storage.postgres import PostgresStore  # noqa: E402

T = TypeVar("T")


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * p)))
    return ordered[index]


def summary(values: list[float]) -> dict[str, float]:
    return {
        "p50": round(percentile(values, 0.50), 2),
        "p95": round(percentile(values, 0.95), 2),
        "p99": round(percentile(values, 0.99), 2),
        "count": float(len(values)),
    }


@dataclass
class Samples:
    values: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def record(self, name: str, milliseconds: float) -> None:
        self.values[name].append(milliseconds)
        self.counts[name] += 1

    @contextlib.contextmanager
    def measure(self, name: str) -> Iterator[None]:
        started = time.perf_counter()
        try:
            yield
        finally:
            self.record(name, (time.perf_counter() - started) * 1000)


def instrumented_call(function: Callable[[], T], samples: Samples, name: str) -> T:
    """Time a pure call without changing its return value."""
    with samples.measure(name):
        return function()


async def instrumented_await(operation: Awaitable[T], samples: Samples, name: str) -> T:
    """Time an awaitable without changing its value or exception behavior."""
    started = time.perf_counter()
    try:
        return await operation
    finally:
        samples.record(name, (time.perf_counter() - started) * 1000)


@dataclass
class Backend:
    name: str
    url: str
    temporary: Path | None = None


def configure_environment(url: str, journal: str) -> None:
    os.environ.update(
        {
            "DATABASE_URL": url,
            "JM_DB_SCHEMA": "jm",
            "JM_ENV": "development",
            "KEY_PEPPER": "diagnostic-key-pepper-12345",
            "ZDR_MASTER_KEY": "d" * 32,
            "CURSOR_SIGNING_KEY": "c" * 32,
            "OPERATOR_TOKEN": "diagnostic-operator",
            "JM_PURGE_JOURNAL_URL": journal,
            "HOOK_ENCRYPTION_KEY": "diagnostic-hook-key",
        }
    )


def migrate(url: str) -> None:
    prior = Path.cwd()
    try:
        os.chdir(HOSTED)
        os.environ["DATABASE_URL"] = url
        command.upgrade(Config("alembic.ini"), "head")
    finally:
        os.chdir(prior)


def sqlite_backend(directory: Path) -> Backend:
    path = directory / "diagnostic.db"
    url = "sqlite:///" + path.as_posix()
    configure_environment(url, "sqlite:///" + (directory / "journal.db").as_posix())
    migrate(url)
    return Backend("sqlite", url, path)


def journal_url(directory: Path) -> str:
    """Return a durable journal URL distinct from the product database."""
    return "sqlite:///" + (directory / ("journal-" + uuid4().hex + ".db")).as_posix()


def postgres_backend() -> Backend | None:
    # Never probe the application's/CI database implicitly.  PostgreSQL is
    # opt-in for this diagnostic so a remote SSL URL cannot contaminate a local
    # run; set JM_DIAGNOSTIC_POSTGRES_URL to a disposable local instance.
    raw = os.environ.get("JM_DIAGNOSTIC_POSTGRES_URL")
    if not raw:
        return None
    base = make_url(raw)
    if base.host not in {"localhost", "127.0.0.1"}:
        return None
    schema = "jm_latency_" + uuid4().hex[:12]
    admin = create_engine(base.set(drivername="postgresql+psycopg2"))
    try:
        with admin.begin() as connection:
            connection.exec_driver_sql('CREATE SCHEMA "' + schema + '"')
    except Exception:
        admin.dispose()
        return None
    finally:
        admin.dispose()
    # asyncpg does not accept libpq's ``options`` connect keyword in every
    # installed driver version.  A dedicated URL supplied by the caller is
    # therefore preferred; inability to establish it is an explicit skip.
    url = base.set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
    configure_environment(url, journal_url(Path(tempfile.gettempdir())))
    try:
        migrate(url)
    except Exception:
        return None
    return Backend("postgresql", url)


def create_test_client(backend: Backend) -> tuple[TestClient, str, str, str]:
    journal = journal_url(backend.temporary.parent if backend.temporary else Path(tempfile.gettempdir()))
    journal_store = ErasureJournal(journal, make_url(backend.url))
    asyncio.run(journal_store.initialize())
    asyncio.run(journal_store.engine.dispose())
    settings = Settings(
        database_url=backend.url,
        jm_db_schema="jm",
        key_pepper="diagnostic-key-pepper-12345",
        zdr_master_key="d" * 32,
        cursor_signing_key="c" * 32,
        operator_token="diagnostic-operator",
        jm_purge_journal_url=journal,
        jm_env="development",
        entity_features_enabled=True,
    )
    store = PostgresStore(backend.url, settings=settings)
    app = create_app(settings=settings, store=store)
    client = TestClient(app)
    tenant_response = client.post(
        "/v1/tenants",
        headers={"Authorization": "Bearer diagnostic-operator"},
        json={"email": "latency-" + uuid4().hex + "@example.test", "zdr": False},
    )
    if tenant_response.status_code != 201:
        client.close()
        raise RuntimeError("tenant setup failed: " + tenant_response.text)
    body = tenant_response.json()
    owner_key = body["owner_key"]
    owner = {"Authorization": "Bearer " + owner_key}
    space_response = client.post(
        "/v1/spaces",
        headers=owner,
        json={
            "name": "latency-space",
            "categories": ["routine"],
            "actions": ["do", "wait"],
            "factors": ["age"],
            "oracle_policy": "fixture",
        },
    )
    if space_response.status_code != 201:
        client.close()
        raise RuntimeError("space setup failed: " + space_response.text)
    return client, body["tenant_id"], space_response.json()["id"], owner_key


def install_wrappers(samples: Samples, gate_enabled: bool) -> Callable[[], None]:
    """Wrap score internals and return a restoration callback."""
    import jm_hosted.conservation.budget as budget
    import jm_hosted.main as main_module
    import jm_hosted.middleware.auth as auth_module
    import jm_hosted.storage.flows as flows

    originals: list[tuple[Any, str, Any]] = []

    def replace(module: Any, name: str, replacement: Any) -> None:
        originals.append((module, name, getattr(module, name)))
        setattr(module, name, replacement)

    original_auth = auth_module.authenticate

    async def auth_wrapper(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            return await original_auth(*args, **kwargs)
        finally:
            samples.record("tenant lookup + auth", (time.perf_counter() - started) * 1000)

    replace(auth_module, "authenticate", auth_wrapper)
    replace(main_module, "authenticate", auth_wrapper)

    original_pair = flows._score_pair

    def score_wrapper(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            return original_pair(*args, **kwargs)
        finally:
            samples.record("scorer.score", (time.perf_counter() - started) * 1000)

    replace(flows, "_score_pair", score_wrapper)

    original_vector = flows.vector

    def vector_wrapper(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            return original_vector(*args, **kwargs)
        finally:
            samples.record("factor extraction / map compilation", (time.perf_counter() - started) * 1000)

    replace(flows, "vector", vector_wrapper)

    original_snapshot = flows._cached_entity_snapshot

    async def snapshot_wrapper(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            return await original_snapshot(*args, **kwargs)
        finally:
            samples.record("entity resolution", (time.perf_counter() - started) * 1000)

    replace(flows, "_cached_entity_snapshot", snapshot_wrapper)

    original_window = flows._gate_window

    async def window_wrapper(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            if not gate_enabled:
                return [], {}, {}
            return await original_window(*args, **kwargs)
        finally:
            samples.record("category gate", (time.perf_counter() - started) * 1000)

    replace(flows, "_gate_window", window_wrapper)

    original_charge = budget.charge

    async def charge_wrapper(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            if gate_enabled:
                return await original_charge(*args, **kwargs)
            return "PROPOSE"
        finally:
            samples.record("tenant conservation charge", (time.perf_counter() - started) * 1000)

    replace(budget, "charge", charge_wrapper)

    def restore() -> None:
        for module, name, original in reversed(originals):
            setattr(module, name, original)

    return restore


def score_workload(backend: Backend, *, gate_enabled: bool, use_entity: bool = False) -> dict[str, Any]:
    samples = Samples()
    client, _, space, owner_key = create_test_client(backend)
    store = cast(Any, client).app.state.store
    entity_id: str | None = None
    sql_values: list[float] = []
    sql_started: list[float] = []
    sql_count = 0

    def before_sql(_: Any, __: Any, ___: Any, ____: Any, _____: Any, ______: Any) -> None:
        nonlocal sql_count
        sql_count += 1
        sql_started.append(time.perf_counter())

    def after_sql(_: Any, __: Any, ___: Any, ____: Any, _____: Any, ______: Any) -> None:
        if sql_started:
            sql_values.append(time.perf_counter() - sql_started.pop())

    sa_event.listen(store.engine.sync_engine, "before_cursor_execute", before_sql)
    sa_event.listen(store.engine.sync_engine, "after_cursor_execute", after_sql)
    restore: Callable[[], None] | None = None
    original_space_write = store.space_write

    @contextlib.asynccontextmanager
    async def measured_space_write(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            async with original_space_write(*args, **kwargs) as session:
                yield session
        finally:
            name = "receipt creation + DB write" if args or kwargs.get("tenant_id") else "rate-limit DB write"
            samples.record(name, (time.perf_counter() - started) * 1000)

    store.space_write = measured_space_write
    totals: list[float] = []
    try:
        auth = {"Authorization": "Bearer " + owner_key}
        if use_entity:
            map_response = client.put(
                f"/v1/spaces/{space}/entity-config",
                headers=auth,
                json={
                    "fields": {"age": [{"path": "state.age", "kind": "number", "minimum": 0, "maximum": 1}]},
                    "mappings": [{"entity_type": "customer", "category": "routine", "factors": {"age": "age"}}],
                },
            )
            if map_response.status_code != 200:
                raise RuntimeError(f"entity map setup failed for {backend.name}: {map_response.text}")
            entity_response = client.post(
                "/v1/entities",
                headers=auth,
                json={"entity_type": "customer", "space_id": space, "state": {"age": 0.5}},
            )
            if entity_response.status_code != 201:
                raise RuntimeError(f"entity setup failed for {backend.name}: {entity_response.text}")
            entity_id = str(entity_response.json()["id"])
        restore = install_wrappers(samples, gate_enabled)
        for index in range(30):
            body: dict[str, Any] = {
                "reference": {"reference_id": "latency-" + str(index)},
                "category": "routine",
            }
            if entity_id is None:
                body["factors"] = {"age": (index % 10) / 10}
            else:
                body["entity_id"] = entity_id
            started = time.perf_counter()
            response = client.post(
                f"/v1/spaces/{space}/score",
                headers={**auth, "Idempotency-Key": str(uuid4())},
                json=body,
            )
            totals.append((time.perf_counter() - started) * 1000)
            if response.status_code != 201:
                raise RuntimeError(f"score failed for {backend.name}: {response.text}")
    finally:
        if restore is not None:
            restore()
        store.space_write = original_space_write
        sa_event.remove(store.engine.sync_engine, "before_cursor_execute", before_sql)
        sa_event.remove(store.engine.sync_engine, "after_cursor_execute", after_sql)
        client.close()
        asyncio.run(store.close())
    primary_segments = [
        "tenant lookup + auth", "entity resolution", "factor extraction / map compilation",
        "scorer.score", "category gate", "tenant conservation charge", "receipt creation + DB write",
    ]
    residual_values = []
    for index, total in enumerate(totals):
        nested = sum(
            samples.values[name][index]
            for name in primary_segments
            if index < len(samples.values.get(name, []))
        )
        residual_values.append(max(0.0, total - nested))
    residual = summary(residual_values)
    sql_summary = summary([value * 1000 for value in sql_values])
    segments: dict[str, Any] = {
        name: summary(values) for name, values in samples.values.items()
    }
    for name in ("entity resolution", "factor extraction / map compilation"):
        if name not in segments:
            segments[name] = {"count": 0.0, "status": "not exercised"}
    segments.update({
        "request parsing + serialization": residual,
        "DB statement execution": sql_summary,
        "propagation queue enqueue": {"count": 0.0, "status": "not exercised"},
    })
    total_p95 = percentile(totals, 0.95)
    ranked = sorted(
        (
            (name, float(value["p95"]))
            for name, value in segments.items()
            if isinstance(value.get("p95"), (int, float))
        ),
        key=lambda item: item[1],
        reverse=True,
    )
    for value in segments.values():
        if isinstance(value.get("p95"), (int, float)):
            value["p95_share_of_request"] = round(
                float(value["p95"]) / total_p95 * 100 if total_p95 else 0.0, 1
            )
    return {
        "backend": backend.name,
        "gate_enabled": gate_enabled,
        "workload": "entity" if use_entity else "raw factors",
        "total": summary(totals),
        "segments": segments,
        "top_3_p95_segments": ranked[:3],
        "sql": {"time": sql_summary, "count": sql_count},
        "request_residual": residual,
        "counts": dict(samples.counts),
    }


async def propagation_profile(backend: Backend, targets: int) -> dict[str, Any]:
    """Measure propagation enqueue and Dream drain for one fan-out shape."""
    # The reusable propagation fixture imports this optional PostgreSQL fixture
    # only for a test function; provide a harmless module for standalone runs.
    concurrency_fixture = sys.modules.setdefault(
        "tests.test_concurrency", types.ModuleType("tests.test_concurrency")
    )
    setattr(concurrency_fixture, "pg_schema", None)
    from test_propagation import FIELDS, Graph  # type: ignore[import]
    import jm_hosted.propagation.engine as propagation_engine
    import jm_hosted.propagation.worker as propagation_worker

    settings = Settings(
        database_url=backend.url,
        jm_db_schema="jm",
        key_pepper="diagnostic-key-pepper-12345",
        zdr_master_key="d" * 32,
        cursor_signing_key="c" * 32,
        operator_token="diagnostic-operator",
        jm_purge_journal_url=journal_url(backend.temporary.parent if backend.temporary else Path(tempfile.gettempdir())),
    )
    store = PostgresStore(backend.url, settings=settings)
    graph = Graph(store.sessions)
    page_values: list[float] = []
    original_apply_page = propagation_engine.apply_page

    async def measured_apply_page(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            return await original_apply_page(*args, **kwargs)
        finally:
            page_values.append((time.perf_counter() - started) * 1000)

    propagation_engine.apply_page = measured_apply_page
    propagation_worker.apply_page = measured_apply_page
    try:
        async with store.sessions.begin() as session:
            await graph.seed(session, targets, rule_type="increment", delta=1)
            completion_started = time.perf_counter()
            started = completion_started
            status = await graph.final(session)
            enqueue_ms = (time.perf_counter() - started) * 1000
        drain_started = time.perf_counter()
        pages = 0
        while True:
            async with store.sessions.begin() as session:
                lease = await claim(session, "latency-diagnostic")
            if lease is None:
                break
            async with store.sessions.begin() as session:
                await process(session, *lease, FIELDS)
            pages += 1
        drain_ms = (time.perf_counter() - drain_started) * 1000
        async with store.sessions() as session:
            pending = int(await session.scalar(
                select(func.count()).select_from(work).where(work.c.status.in_(("queued", "running")))
            ) or 0)
            applied = int(await session.scalar(
                select(func.count()).select_from(effects).where(effects.c.event == graph.event)
            ) or 0)
        return {
            "backend": backend.name,
            "targets": targets,
            "enqueue_ms": round(enqueue_ms, 2),
            "drain_ms": round(drain_ms, 2),
            "completion_ms": round((time.perf_counter() - completion_started) * 1000, 2),
            "per_page_ms": summary(page_values),
            "per_target_ms": round(sum(page_values) / applied, 2) if applied else 0.0,
            "pages": pages,
            "pending": pending,
            "applied": applied,
            "status": status,
        }
    finally:
        propagation_engine.apply_page = original_apply_page
        propagation_worker.apply_page = original_apply_page
        await store.close()


async def propagation_contention_profile(backend: Backend) -> dict[str, Any]:
    """Run five concurrent four-target finalizations against one store."""
    concurrency_fixture = sys.modules.setdefault(
        "tests.test_concurrency", types.ModuleType("tests.test_concurrency")
    )
    setattr(concurrency_fixture, "pg_schema", None)
    from test_propagation import Graph  # type: ignore[import]

    store = PostgresStore(backend.url)
    graphs = [Graph(store.sessions) for _ in range(5)]
    try:
        for graph in graphs:
            async with store.sessions.begin() as session:
                await graph.seed(session, 4, rule_type="increment", delta=1)

        async def finalize(graph: Any) -> dict[str, Any]:
            started = time.perf_counter()
            try:
                async with store.sessions.begin() as session:
                    status = await graph.final(session)
                return {"latency_ms": (time.perf_counter() - started) * 1000, "status": status}
            except Exception as exc:  # contention failures are diagnostic data, not harness failure
                return {"latency_ms": (time.perf_counter() - started) * 1000, "error": type(exc).__name__}

        results = await asyncio.gather(*(finalize(graph) for graph in graphs))
        latencies = [float(result["latency_ms"]) for result in results]
        errors = [result["error"] for result in results if "error" in result]
        async with store.sessions() as session:
            depth = int(await session.scalar(
                select(func.count()).select_from(work).where(work.c.status.in_(("queued", "running")))
            ) or 0)
        return {
            "backend": backend.name,
            "concurrent_verifications": 5,
            "targets_each": 4,
            "latency": summary(latencies),
            "queue_depth_after_enqueue": depth,
            "errors": errors,
            "completed": len(latencies) - len(errors),
        }
    finally:
        await store.close()


async def sustained_queue_profile(backend: Backend) -> dict[str, Any]:
    """Measure peak queue depth and drain rate for five ten-target chains."""
    concurrency_fixture = sys.modules.setdefault(
        "tests.test_concurrency", types.ModuleType("tests.test_concurrency")
    )
    setattr(concurrency_fixture, "pg_schema", None)
    from test_propagation import Graph  # type: ignore[import]

    store = PostgresStore(backend.url)
    graphs = [Graph(store.sessions) for _ in range(5)]
    try:
        for graph in graphs:
            async with store.sessions.begin() as session:
                await graph.seed(session, 10, rule_type="increment", delta=1)

        async def enqueue(graph: Any) -> str:
            async with store.sessions.begin() as session:
                return await graph.final(session)

        enqueue_started = time.perf_counter()
        statuses = await asyncio.gather(*(enqueue(graph) for graph in graphs))
        enqueue_ms = (time.perf_counter() - enqueue_started) * 1000
        async with store.sessions() as session:
            peak_depth = int(await session.scalar(
                select(func.count()).select_from(work).where(work.c.status.in_(("queued", "running")))
            ) or 0)
        drain_started = time.perf_counter()
        pages = 0
        while True:
            async with store.sessions.begin() as session:
                lease = await claim(session, "latency-sustained")
            if lease is None:
                break
            async with store.sessions.begin() as session:
                await process(session, *lease, {"project": {"value"}, "person": {"derived"}})
            pages += 1
        drain_ms = (time.perf_counter() - drain_started) * 1000
        async with store.sessions() as session:
            applied = int(await session.scalar(
                select(func.count()).select_from(effects).where(
                    effects.c.event.in_([graph.event for graph in graphs]), effects.c.status == "applied"
                )
            ) or 0)
        return {
            "backend": backend.name,
            "chains": len(graphs),
            "targets_each": 10,
            "statuses": statuses,
            "enqueue_ms": round(enqueue_ms, 2),
            "peak_queue_depth": peak_depth,
            "drain_ms": round(drain_ms, 2),
            "drain_rate_effects_per_second": round(applied / (drain_ms / 1000), 2) if drain_ms else 0.0,
            "pages": pages,
            "applied": applied,
        }
    finally:
        await store.close()


async def recovery_profile(backend: Backend) -> dict[str, Any]:
    """Expire a claimed worker lease and verify a replacement drains it."""
    concurrency_fixture = sys.modules.setdefault(
        "tests.test_concurrency", types.ModuleType("tests.test_concurrency")
    )
    setattr(concurrency_fixture, "pg_schema", None)
    from test_propagation import FIELDS, Graph  # type: ignore[import]
    from jm_hosted.db.models import entity_dream_tenant_slots

    store = PostgresStore(backend.url)
    graph = Graph(store.sessions)
    started = time.perf_counter()
    try:
        async with store.sessions.begin() as session:
            await graph.seed(session, 5)
            status = await graph.final(session)
            lease = await claim(session, "killed-worker")
        if lease is None:
            raise RuntimeError("worker could not claim queued chain")
        async with store.sessions.begin() as session:
            expired = datetime.now(timezone.utc) - timedelta(seconds=1)
            await session.execute(update(work).where(work.c.id == graph.event).values(due_at=expired))
            await session.execute(update(entity_dream_tenant_slots).where(
                entity_dream_tenant_slots.c.tenant_id == graph.tenant
            ).values(lease_until=expired))
            replacement = await claim(session, "replacement-worker")
        if replacement is None:
            raise RuntimeError("replacement worker could not recover expired chain")
        async with store.sessions.begin() as session:
            await process(session, *replacement, FIELDS)
        async with store.sessions() as session:
            applied = int(await session.scalar(
                select(func.count()).select_from(effects).where(
                    effects.c.event == graph.event, effects.c.status == "applied"
                )
            ) or 0)
        return {
            "backend": backend.name,
            "initial_status": status,
            "worker_killed_after_claim": True,
            "recovered": True,
            "applied": applied,
            "recovery_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    finally:
        await store.close()


def run_backend(backend: Backend) -> dict[str, Any]:
    enabled = score_workload(backend, gate_enabled=True)
    disabled = score_workload(backend, gate_enabled=False)
    return {
        "scoring": [enabled, disabled],
        "conservation_gate": {
            "enabled_p95_ms": enabled["total"]["p95"],
            "disabled_p95_ms": disabled["total"]["p95"],
            "delta_p95_ms": round(enabled["total"]["p95"] - disabled["total"]["p95"], 2),
            "charge_p95_ms": enabled["segments"].get("tenant conservation charge", {}).get("p95", 0.0),
            "category_window_p95_ms": enabled["segments"].get("category gate", {}).get("p95", 0.0),
        },
        "propagation": [
            asyncio.run(propagation_profile(backend, targets))
            for targets in (0, 1, 4, 10)
        ],
        "contention": asyncio.run(propagation_contention_profile(backend)),
        "sustained_queue": asyncio.run(sustained_queue_profile(backend)),
        "recovery": asyncio.run(recovery_profile(backend)),
        "entity_scoring": score_workload(backend, gate_enabled=True, use_entity=True),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="jm-latency-") as temporary:
        backends = [sqlite_backend(Path(temporary))]
        postgres = postgres_backend()
        if postgres is not None:
            backends.append(postgres)
        # Hosted request telemetry is useful in production but obscures the
        # machine-readable diagnostic payload, so keep it out of stdout.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            logging.disable(logging.CRITICAL)
            try:
                output = {backend.name: run_backend(backend) for backend in backends}
            finally:
                logging.disable(logging.NOTSET)
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
