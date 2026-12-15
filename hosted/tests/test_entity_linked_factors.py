from uuid import UUID, uuid4
from typing import Any

from .test_entity_links import entity, link
from .p3_helpers import tenant
from sqlalchemy import create_engine, text
from time import perf_counter
import asyncio
import sqlite3
from pathlib import Path
from sqlalchemy.engine import make_url
from jm_hosted.config import Settings
from jm_hosted.purge import run_queue
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.storage.entity_snapshot import receipt_factors
from jm_hosted.storage.seal_legacy import seal_legacy
from jm_hosted.db.models import decisions
from sqlalchemy import select, update
import pytest


def test_issued_neighbor_survives_unlink_for_erasure(client: Any, headers: dict[str, str]) -> None:
    space = client.post("/v1/spaces", headers=headers, json={"name": "linked", "categories": ["visit"],
        "actions": ["stay", "leave"], "factors": ["level"], "oracle_policy": "reported"}).json()["id"]
    a = entity(client, headers, space, "project")
    b = entity(client, headers, space, "system", level=4)
    edge = link(client, headers, a, b, "intake").json()["id"]
    spec = {"fields": {"reading": [{"path": "state.level", "kind": "number", "minimum": 0, "maximum": 5,
        "linked_entity": {"relationship": "intake", "direction": "out"}}]}, "mappings": [
        {"category": "visit", "entity_type": "project", "factors": {"level": "reading"}}]}
    assert client.put(f"/v1/spaces/{space}/entity-config", headers=headers, json=spec).is_success
    scored = client.post(f"/v1/spaces/{space}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
        json={"entity_id": a, "category": "visit", "reference": {"reference_id": "visit"}})
    assert scored.is_success, scored.text
    rid = UUID(scored.json()["receipt_id"])
    assert client.app.state.decisions[rid].factors == (0.8,)
    assert client.delete(f"/v1/entities/{a}/links/{edge}", headers=headers).is_success
    assert client.patch(f"/v1/entities/{b}", headers=headers, json={"state": {"level": 0}}).is_success
    assert client.delete(f"/v1/entities/{b}", headers=headers).is_success
    assert rid not in client.app.state.decisions


@pytest.mark.parametrize(("kind", "field", "value"), [("intake", "triage", 3), ("member", "visits", 4)])
def test_durable_linked_receipt_and_erasure(db_client: Any, migrated_url: str, tmp_path: Path,
                                          kind: str, field: str, value: int) -> None:
    owner, headers = tenant(db_client)
    db_client.app.state.entity_feature_tenants.add(owner)
    sid = db_client.post("/v1/spaces", headers=headers, json={"name": "linked", "categories": ["visit"],
        "actions": ["stay", "leave"], "factors": ["level"], "oracle_policy": "fixture"}).json()["id"]
    a = entity(db_client, headers, sid, "project")
    b = entity(db_client, headers, sid, "system" if kind == "intake" else "person", **{field: value})
    edge = link(db_client, headers, a, b, kind).json()["id"]
    spec = {"fields": {"reading": [{"path": "state." + field, "kind": "number", "minimum": 0, "maximum": 5,
        "linked_entity": {"relationship": kind, "direction": "out", "aggregate": "mean", "limit": 32}}]},
        "mappings": [{"category": "visit", "entity_type": "project", "factors": {"level": "reading"}}]}
    assert db_client.put(f"/v1/spaces/{sid}/entity-config", headers=headers, json=spec).is_success
    if kind == "member":
        for _ in range(7):
            neighbor = entity(db_client, headers, sid, "person", visits=1)
            assert link(db_client, headers, a, neighbor, kind).is_success
    samples = []
    for _ in range(20):
        started = perf_counter()
        score = db_client.post(f"/v1/spaces/{sid}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
            json={"entity_id": a, "category": "visit", "reference": {"reference_id": "visit"}})
        assert score.is_success, score.text
        samples.append((perf_counter() - started) * 1000)
    print(f"{kind} score p95 {sorted(samples)[18]:.2f} ms across {len(samples)} receipts")
    rid = score.json()["receipt_id"]
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT source_revision, edge_revision FROM entity_dependencies "
                "WHERE receipt_id=:rid AND source_id=:peer"), {"rid": rid, "peer": b}).one() == (2, 1)
            assert '"ct"' in conn.scalar(text("SELECT metadata FROM entity_links WHERE id=:edge"), {"edge": edge})
        with engine.begin() as conn:
            stored = conn.scalar(select(decisions.c.factors).where(decisions.c.receipt_id == rid))
            assert isinstance(stored, list) and isinstance(stored[0], dict) and "ct" in stored[0]
            issued = receipt_factors(stored, owner, rid)
            assert issued is not None and len(issued) == 1
            conn.execute(update(decisions).where(decisions.c.receipt_id == rid).values(factors=issued))
        async def reseal() -> None:
            store = PostgresStore(migrated_url)
            try:
                assert await seal_legacy(store) == (1, 0)
                assert await seal_legacy(store) == (0, 0)
            finally:
                await store.engine.dispose()
        asyncio.run(reseal())
        with engine.connect() as conn:
            restored = conn.scalar(select(decisions.c.factors).where(decisions.c.receipt_id == rid))
            assert isinstance(restored, list) and isinstance(restored[0], dict) and receipt_factors(restored, owner, rid) == issued
        assert db_client.delete(f"/v1/entities/{a}/links/{edge}", headers=headers).is_success
        backup = tmp_path / "restored.db"
        with sqlite3.connect(str(make_url(migrated_url).database)) as live, sqlite3.connect(backup) as copy:
            live.backup(copy)
        deleted = db_client.delete(f"/v1/entities/{b}", headers=headers)
        assert deleted.is_success, deleted.text
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM decisions WHERE receipt_id=:rid"), {"rid": rid}) == 0
        async def replay() -> None:
            url = "sqlite:///" + backup.as_posix()
            store = PostgresStore(url, settings=Settings(database_url=url))
            try:
                assert await run_queue(store, replay=True) == 0
            finally:
                await store.close()
        asyncio.run(replay())
        with sqlite3.connect(backup) as restored:
            assert restored.execute("SELECT count(*) FROM decisions WHERE receipt_id=?", (rid,)).fetchone() == (0,)
            assert restored.execute("SELECT count(*) FROM entities WHERE id=?", (a,)).fetchone() == (1,)
    finally:
        engine.dispose()
