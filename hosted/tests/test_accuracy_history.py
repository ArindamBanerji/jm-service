"""Space-scoped history uses final label time and samples only completed windows."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

from sqlalchemy import create_engine, insert, select

from jm_hosted.db.models import decisions, observations
from tests.p3_helpers import score, space, tenant
from tests.test_zdr import _verify

START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def _history(client, headers, sid, limit=200):
    response = client.get(f"/v1/spaces/{sid}/accuracy-history", headers=headers,
                          params={"max_points": limit})
    assert response.status_code == 200, response.text
    return response.json()


def _memory_rows(client, sid, rows):
    state = client.app.state
    for index, receipt, at, verdict in rows:
        state.decisions[receipt] = SimpleNamespace(
            tenant="tenant-a", space_id=UUID(sid), scored_at=START - timedelta(minutes=index))
        state.observations[receipt, str(index)] = {
            "at": at, "response": SimpleNamespace(verdict=verdict)}


def _rows(n):
    # Insert equal-time pairs in reverse receipt order. Earlier scores verify later.
    return [(i, UUID(int=(i ^ 1) + 1), START + timedelta(minutes=i // 2),
             "OVERRIDE" if i % 4 == 0 else "CONFIRM") for i in range(n)]


def test_verification_order_and_equal_times(client, headers, created_space):
    _memory_rows(client, created_space, reversed(_rows(4)))
    points = _history(client, headers, created_space)["points"]
    assert [p["cumulative_confirmed"] for p in points] == [1, 1, 2, 3]
    assert [p["rolling_n"] for p in points] == [1, 2, 3, 4]
    assert [p["verified_at"] for p in points] == [
        "2025-01-01T00:00:00Z", "2025-01-01T00:00:00Z",
        "2025-01-01T00:01:00Z", "2025-01-01T00:01:00Z"]


def test_no_label_and_duplicate_replay(client, headers):
    sid = space(client, headers)
    receipt = score(client, headers, sid)["receipt_id"]
    reference = client.app.state.decisions[UUID(receipt)].reference_id
    pending = _verify(client, "tenant-a", headers, sid, receipt, reference, state="pending")
    assert pending.json()["verdict"] == "NO_LABEL"
    assert _history(client, headers, sid) == {"total_verified": 0, "points": []}
    final = _verify(client, "tenant-a", headers, sid, receipt, reference)
    assert final.status_code == 200, final.text
    before = _history(client, headers, sid)
    replay = client.post(final.request.url.path, headers={**headers, "Content-Type": "application/json"},
                         content=final.request.content)
    assert replay.json() == final.json()
    assert before["total_verified"] == 1
    assert _history(client, headers, sid) == before


def test_late_label_and_last_50_across_sampling_boundary(client, headers, created_space):
    rows = _rows(104)
    _memory_rows(client, created_space, rows)
    history = _history(client, headers, created_space, 3)
    assert history["total_verified"] == 104
    points = history["points"]
    assert [p["verified_count"] for p in points] == [1, 53, 104]
    labels = [r[3] == "CONFIRM" for r in sorted(rows, key=lambda r: (r[2], r[1]))]
    for p in points:
        n = p["verified_count"]
        recent = labels[max(0, n - 50):n]
        assert p["cumulative_confirmed"] == sum(labels[:n])
        assert p["cumulative_accuracy"] == sum(labels[:n]) / n
        assert p["rolling_n"] == len(recent)
        assert p["rolling_confirmed"] == sum(recent)
        assert p["rolling_accuracy"] == sum(recent) / len(recent)


def test_history_sql_memory_parity(client, headers, created_space, db_client, migrated_url):
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    _, foreign = tenant(db_client)
    path = f"/v1/spaces/{sid}/accuracy-history"
    assert db_client.get(path, headers=foreign).status_code == 404
    assert _history(db_client, owner, sid) == {"total_verified": 0, "points": []}
    seed = score(db_client, owner, sid)
    rows = _rows(104)
    _memory_rows(client, created_space, rows)
    engine = create_engine(migrated_url)
    try:
        with engine.begin() as conn:
            template = dict(conn.execute(select(decisions).where(
                decisions.c.receipt_id == seed["receipt_id"])).mappings().one())
            for i, receipt, at, verdict in rows:
                conn.execute(insert(decisions).values({**template, "receipt_id": str(receipt),
                    "request_key": str(uuid4()), "scored_at": START - timedelta(minutes=i)}))
                observation = dict(receipt_id=str(receipt), evidence_hash="fixture", observed_at=START,
                                   verified_at=at, oracle_version="fixture", executed_action="do", response={})
                for label in ("NO_LABEL", verdict):
                    conn.execute(insert(observations).values(**observation, id=str(uuid4()),
                        evidence_id=str(uuid4()), verdict=label,
                        resolved_action=None if label == "NO_LABEL" else "do"))
    finally:
        engine.dispose()
    for limit in (2, 7, 103, 104, 500):
        actual = _history(db_client, owner, sid, limit)
        assert actual == _history(client, headers, created_space, limit)
        assert len(actual["points"]) == min(104, limit)


def test_empty_and_cross_tenant_history(client, headers, created_space):
    assert _history(client, headers, created_space) == {"total_verified": 0, "points": []}
    path = f"/v1/spaces/{created_space}/accuracy-history"
    assert client.get(path, headers={"X-API-Key": "demo-owner-b"}).status_code == 404
    assert client.get(f"/v1/spaces/{uuid4()}/accuracy-history", headers=headers).status_code == 404
    assert client.get(path).status_code == 401
    for invalid in (1, 501):
        assert client.get(path, headers=headers, params={"max_points": invalid}).status_code == 422
