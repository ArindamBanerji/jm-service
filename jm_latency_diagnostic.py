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
import json
import os
import sys
import tempfile
import time
import types
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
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

    @contextlib.contextmanager
    def measure(self, name: str) -> Iterator[None]:
        started = time.perf_counter()
        try:
            yield
        finally:
            self.values[name].append((time.perf_counter() - started) * 1000)
            self.counts[name] += 1


def instrumented_call(function: Callable[[], T], samples: Samples, name: str) -> T:
    """Time a pure call without changing its return value."""
    with samples.measure(name):
        return function()

    async def await_value(self, name: str, operation: Awaitable[T]) -> T:
        started = time.perf_counter()
        try:
            return await operation
        finally:
            self.values[name].append((time.perf_counter() - started) * 1000)
            self.counts[name] += 1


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
            samples.values["tenant lookup + auth"].append(
                (time.perf_counter() - started) * 1000
            )

    replace(auth_module, "authenticate", auth_wrapper)
    replace(main_module, "authenticate", auth_wrapper)

    original_pair = flows._score_pair

    def score_wrapper(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            return original_pair(*args, **kwargs)
        finally:
            samples.values["scorer.score"].append(
                (time.perf_counter() - started) * 1000
            )

    replace(flows, "_score_pair", score_wrapper)

    original_window = flows._gate_window

    async def window_wrapper(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            return await original_window(*args, **kwargs)
        finally:
            samples.values["category gate"].append(
                (time.perf_counter() - started) * 1000
            )

    replace(flows, "_gate_window", window_wrapper)

    original_charge = budget.charge

    async def charge_wrapper(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            if gate_enabled:
                return await original_charge(*args, **kwargs)
            return "PROPOSE"
        finally:
            samples.values["tenant conservation charge"].append(
                (time.perf_counter() - started) * 1000
            )

    replace(budget, "charge", charge_wrapper)

    def restore() -> None:
        for module, name, original in reversed(originals):
            setattr(module, name, original)

    return restore


def score_workload(backend: Backend, *, gate_enabled: bool) -> dict[str, Any]:
    samples = Samples()
    client, _, space, owner_key = create_test_client(backend)
    store = cast(Any, client).app.state.store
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
    restore = install_wrappers(samples, gate_enabled)
    totals: list[float] = []
    try:
        auth = {"Authorization": "Bearer " + owner_key}
        for index in range(30):
            started = time.perf_counter()
            response = client.post(
                f"/v1/spaces/{space}/score",
                headers={**auth, "Idempotency-Key": str(uuid4())},
                json={
                    "reference": {"reference_id": "latency-" + str(index)},
                    "category": "routine",
                    "factors": {"age": (index % 10) / 10},
                },
            )
            totals.append((time.perf_counter() - started) * 1000)
            if response.status_code != 201:
                raise RuntimeError(f"score failed for {backend.name}: {response.text}")
    finally:
        restore()
        sa_event.remove(store.engine.sync_engine, "before_cursor_execute", before_sql)
        sa_event.remove(store.engine.sync_engine, "after_cursor_execute", after_sql)
        client.close()
    segment_p95 = sum(
        percentile(values, 0.95)
        for name, values in samples.values.items()
        if name != "tenant lookup + auth"
    )
    residual = summary([max(0.0, value - segment_p95) for value in totals])
    sql_summary = summary([value * 1000 for value in sql_values])
    segments: dict[str, Any] = {
        name: summary(values) for name, values in samples.values.items()
    }
    segments.update({
        "request parsing + serialization": residual,
        "entity resolution": {"count": 0.0, "status": "not exercised"},
        "factor extraction / map compilation": {"count": 0.0, "status": "not exercised"},
        "receipt creation + DB write": sql_summary,
        "propagation queue enqueue": {"count": 0.0, "status": "not exercised"},
    })
    return {
        "backend": backend.name,
        "gate_enabled": gate_enabled,
        "total": summary(totals),
        "segments": segments,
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
    try:
        async with store.sessions.begin() as session:
            await graph.seed(session, targets, rule_type="increment", delta=1)
            started = time.perf_counter()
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
            pending = int(
                await session.scalar(
                    select(work.c.id)
                    .where(work.c.status.in_(("queued", "running")))
                    .limit(1)
                )
                is not None
            )
            applied = int(await session.scalar(
                select(func.count()).select_from(effects).where(effects.c.event == graph.event)
            ) or 0)
        return {
            "backend": backend.name,
            "targets": targets,
            "enqueue_ms": round(enqueue_ms, 2),
            "drain_ms": round(drain_ms, 2),
            "pages": pages,
            "pending": pending,
            "applied": applied,
            "status": status,
        }
    finally:
        await store.close()


def run_backend(backend: Backend) -> dict[str, Any]:
    return {
        "scoring": [
            score_workload(backend, gate_enabled=True),
            score_workload(backend, gate_enabled=False),
        ],
        "propagation": [
            asyncio.run(propagation_profile(backend, targets))
            for targets in (0, 1, 4, 10)
        ],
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
        output = {backend.name: run_backend(backend) for backend in backends}
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
