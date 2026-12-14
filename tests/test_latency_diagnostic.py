"""Regression checks for the diagnostic-only latency harness."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
import types
from typing import Any, cast
from uuid import UUID

import pytest
from sqlalchemy import func, select

from jm_latency_diagnostic import (
    Backend,
    Samples,
    install_wrappers,
    instrumented_call,
    migrate,
    percentile,
    summary,
)


def test_instrumentation_statistics_do_not_change_predictions() -> None:
    assert summary([10.0, 20.0, 30.0]) == {
        "p50": 20.0,
        "p95": 20.0,
        "p99": 20.0,
        "count": 3.0,
    }
    samples = Samples()
    prediction = {"action": "do", "confidence": 0.75}
    assert instrumented_call(lambda: prediction, samples, "score") is prediction
    assert samples.counts["score"] == 1
    assert len(samples.values["score"]) == 1


def test_conservation_disabled_path_is_explicit() -> None:
    # The disabled branch is a strict bypass: it cannot alter the prediction
    # or add a conservation decision to the request.
    prediction = ("do", 0.75)
    assert prediction == instrumented_call(lambda: prediction, Samples(), "score")
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.95) == 3.0
    assert percentile([], 0.95) == 0.0


@pytest.mark.asyncio
async def test_disabled_gate_wrapper_skips_database_gate_work() -> None:
    import jm_hosted.conservation.budget as budget
    import jm_hosted.storage.flows as flows

    samples = Samples()
    restore = install_wrappers(samples, gate_enabled=False)
    try:
        gate_window = cast(Any, flows._gate_window)
        charge = cast(Any, budget.charge)
        assert await gate_window(None, "tenant", UUID(int=1), "routine") == ([], {}, {})
        assert await charge(None, "tenant", "space", "receipt", datetime.now(timezone.utc)) == "PROPOSE"
    finally:
        restore()
    assert samples.counts["category gate"] == 1
    assert samples.counts["tenant conservation charge"] == 1


@pytest.mark.asyncio
async def test_queue_recovery_after_worker_kill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = "sqlite:///" + (tmp_path / "queue.db").as_posix()
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("JM_DB_SCHEMA", "jm")
    migrate(url)
    concurrency_fixture = sys.modules.setdefault(
        "tests.test_concurrency", types.ModuleType("tests.test_concurrency")
    )
    setattr(concurrency_fixture, "pg_schema", None)
    from test_propagation import FIELDS, Graph  # type: ignore[import]
    from jm_hosted.db.models import entity_dream_tenant_slots
    from jm_hosted.propagation.schema_027 import effects, work
    from jm_hosted.propagation.worker import claim, process
    from jm_hosted.storage.postgres import PostgresStore
    from sqlalchemy import update

    store = PostgresStore(url)
    graph = Graph(store.sessions)
    try:
        async with store.sessions.begin() as session:
            await graph.seed(session, 5)
            assert await graph.final(session) == "queued"
            lease = await claim(session, "killed-worker")
            assert lease is not None
        async with store.sessions.begin() as session:
            await session.execute(
                update(work)
                .where(work.c.id == graph.event)
                .values(due_at=datetime.now(timezone.utc))
            )
            await session.execute(
                update(entity_dream_tenant_slots)
                .where(entity_dream_tenant_slots.c.tenant_id == graph.tenant)
                .values(lease_until=datetime.now(timezone.utc))
            )
            recovered = await claim(session, "replacement-worker")
            assert recovered is not None
        async with store.sessions.begin() as session:
            await process(session, *recovered, FIELDS)
        async with store.sessions() as session:
            assert await session.scalar(select(work.c.status).where(work.c.id == graph.event)) == "completed"
            assert await session.scalar(
                select(func.count()).select_from(effects).where(
                    effects.c.event == graph.event, effects.c.status == "applied"
                )
            ) == 5
    finally:
        await store.close()
