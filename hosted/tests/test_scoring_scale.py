"""Bounded SQL work for gate, JEV, and ledger reads."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, insert, select, update

from jm_hosted.db.models import decisions, monthly_usage, observations
from jm_hosted.scoring.gate import category_gate
from jm_hosted.scoring.jev_measure import measure_jev
from jm_hosted.storage.flows import _decision
from tests.p3_helpers import score, space, tenant
from tests.test_zdr import _verify


def _seed(engine: Engine, client: TestClient, owner: dict[str, str], sid: str,
          count: int = 205) -> None:
    score(client, owner, sid)
    with engine.begin() as conn:
        template = dict(conn.execute(select(decisions).where(decisions.c.space_id == sid)).mappings().one())
        now = datetime.now(timezone.utc)
        rows = []
        final_rows = []
        for index in range(count):
            receipt = str(uuid4())
            scored_at = now - timedelta(seconds=count - index + 1)
            rows.append({**template, "receipt_id": receipt, "request_key": str(uuid4()),
                         "reference_id": f"scale_{index}", "scored_at": scored_at})
            if index >= count - 30:
                final_rows.append({"id": str(uuid4()), "receipt_id": receipt,
                                   "evidence_id": f"evidence_{index}", "evidence_hash": "test",
                                   "observed_at": scored_at, "verified_at": now,
                                   "oracle_version": "fixture", "verdict": "CONFIRM",
                                   "evidence_source": "reported", "executed_action": template["action"],
                                   "resolved_action": template["action"], "response": {}})
        conn.execute(insert(decisions), rows)
        conn.execute(insert(observations), final_rows)


@pytest.fixture
def seeded(db_client: TestClient, migrated_url: str) -> Iterator[tuple[TestClient, Engine, str, dict[str, str], str]]:
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    engine = create_engine(migrated_url)
    _seed(engine, db_client, owner, sid)
    yield db_client, engine, tid, owner, sid
    engine.dispose()


def _sql(client: TestClient, action: Callable[[], object]) -> list[str]:
    statements: list[str] = []
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.store.engine.sync_engine

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.upper())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        action()
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    return statements


def test_gate_bounded_query(seeded) -> None:
    client, _, _, owner, sid = seeded
    statements = _sql(client, lambda: client.get(f"/v1/spaces/{sid}/gate", headers=owner))
    gate_queries = [sql for sql in statements if "FROM DECISIONS" in sql and "CATEGORY" in sql]
    assert gate_queries and all("LIMIT" in sql for sql in gate_queries)
    assert all("JOIN DECISIONS" not in sql for sql in statements if "FROM OBSERVATIONS" in sql)


def test_gate_result_matches_full_scan(seeded) -> None:
    client, engine, _, owner, sid = seeded
    with engine.connect() as conn:
        rows = conn.execute(select(decisions).where(decisions.c.space_id == sid)).mappings().all()
        finals = {UUID(row.receipt_id): row.verdict for row in conn.execute(
            select(observations.c.receipt_id, observations.c.verdict).where(
                observations.c.verdict != "NO_LABEL"))}
    expected = category_gate("routine", [_decision(row) for row in rows], finals)
    response = client.get(f"/v1/spaces/{sid}/gate", headers=owner)
    assert response.status_code == 200, response.text
    assert response.json()["categories"][0]["signal"] == expected.signal
    assert response.json()["categories"][0]["verified"] == expected.verified
    assert response.json()["categories"][0]["status"] == expected.status


def test_score_uses_bounded_gate_window(seeded) -> None:
    client, _, _, owner, sid = seeded
    statements = _sql(client, lambda: score(client, owner, sid))
    assert any("FROM DECISIONS" in sql and "CATEGORY" in sql and "LIMIT" in sql
               for sql in statements)
    assert all("JOIN DECISIONS" not in sql for sql in statements if "FROM OBSERVATIONS" in sql)


def test_verify_uses_bounded_gate_window(seeded) -> None:
    client, engine, tid, owner, sid = seeded
    receipt = score(client, owner, sid)["receipt_id"]
    with engine.connect() as conn:
        reference = conn.execute(select(decisions.c.reference_id).where(
            decisions.c.receipt_id == receipt)).scalar_one()
    statements = _sql(client, lambda: _verify(client, tid, owner, sid, receipt, reference))
    assert any("FROM DECISIONS" in sql and "CATEGORY" in sql and "LIMIT" in sql
               for sql in statements)
    assert any("FROM OBSERVATIONS" in sql and "IN (" in sql for sql in statements)


def test_gate_excludes_old_final_verdicts(seeded) -> None:
    client, engine, _, owner, sid = seeded
    with engine.begin() as conn:
        old = conn.execute(select(decisions.c.receipt_id, decisions.c.action, decisions.c.scored_at)
                           .where(decisions.c.space_id == sid)
                           .order_by(decisions.c.scored_at).limit(1)).one()
        conn.execute(insert(observations).values(
            id=str(uuid4()), receipt_id=old.receipt_id, evidence_id="old_final", evidence_hash="test",
            observed_at=old.scored_at, verified_at=datetime.now(timezone.utc), oracle_version="fixture",
            verdict="CONFIRM", evidence_source="reported", executed_action=old.action,
            resolved_action=old.action, response={}))
    result = client.get(f"/v1/spaces/{sid}/gate", headers=owner)
    assert result.status_code == 200
    assert result.json()["categories"][0]["verified"] == 30


def test_gate_window_has_composite_index(seeded) -> None:
    _, engine, _, _, sid = seeded
    with engine.connect() as conn:
        names = {row[1] for row in conn.exec_driver_sql("PRAGMA index_list('decisions')")}
        plan = conn.exec_driver_sql(
            "EXPLAIN QUERY PLAN SELECT receipt_id FROM decisions "
            "WHERE space_id = ? AND category = ? "
            "ORDER BY scored_at DESC, receipt_id DESC LIMIT 100", (sid, "routine")).all()
    assert "decisions_gate_window" in names
    assert any("decisions_gate_window" in row[-1] for row in plan)


def test_jev_paginated(seeded) -> None:
    """The fixed aggregate response is bounded without changing its wire shape."""
    client, engine, _, owner, sid = seeded
    with engine.connect() as conn:
        rows = conn.execute(select(decisions).where(decisions.c.space_id == sid)).mappings().all()
        obs = conn.execute(select(observations)).mappings().all()
    expected = measure_jev(rows, obs).model_dump(mode="json")
    response = client.get(f"/v1/spaces/{sid}/jev/report", headers=owner)
    assert response.status_code == 200, response.text
    assert response.json() == expected
    statements = _sql(client, lambda: client.get(f"/v1/spaces/{sid}/jev/report", headers=owner))
    assert any("COUNT(" in sql and "FROM DECISIONS" in sql for sql in statements)
    assert not any("SELECT DECISIONS." in sql for sql in statements)


def test_jev_empty_space(db_client: TestClient) -> None:
    _, owner = tenant(db_client)
    sid = space(db_client, owner)
    result = db_client.get(f"/v1/spaces/{sid}/jev/report", headers=owner)
    assert result.status_code == 200
    assert result.json()["scored"] == 0
    assert result.json()["coverage"] is None


def test_ledger_no_total_scan(seeded) -> None:
    client, engine, tid, owner, sid = seeded
    with engine.begin() as conn:
        conn.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(plan="pro"))
    response = client.get(f"/v1/spaces/{sid}/ledger", headers=owner, params={"limit": 5})
    assert response.status_code == 200, response.text
    assert len(response.json()["items"]) == 5
    statements = _sql(client, lambda: client.get(f"/v1/spaces/{sid}/ledger", headers=owner,
                                                    params={"limit": 5}))
    assert not any("COUNT(" in sql and "LEDGER_EVENTS" in sql for sql in statements)
    assert any("LIMIT" in sql and "LEDGER_EVENTS" in sql for sql in statements)
