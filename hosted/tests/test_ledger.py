from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, select, update

from jm_hosted.db.models import billing_accounts, decisions, monthly_usage, observations
from jm_hosted.storage import flows
from tests.p3_helpers import score, space, tenant
from tests.test_zdr import _verify


@pytest.fixture
def engine(migrated_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    monkeypatch.setenv("CURSOR_SIGNING_KEY", "a" * 32)
    db = create_engine(migrated_url)
    try:
        yield db
    finally:
        db.dispose()


def _plan(engine: Engine, tid: str, name: str) -> None:
    with engine.begin() as conn:
        conn.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(plan=name))


def test_development_free_ledger(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    url = f"/v1/spaces/{created_space}/ledger"
    assert client.get(url, headers=headers).status_code == 403
    assert client.get(url, headers={"X-API-Key": "demo-owner-b"}).status_code == 404


def test_plans_roles_and_foreign_space(db_client: TestClient, engine: Engine) -> None:
    tid, owner = tenant(db_client)
    url = f"/v1/spaces/{space(db_client, owner)}/ledger"
    for name in ("free",):
        _plan(engine, tid, name)
        assert db_client.get(url, headers=owner).status_code == 403
    for name in ("pro", "business"):
        _plan(engine, tid, name)
        assert db_client.get(url, headers=owner).json() == {"items": [], "next_cursor": None}
    for role in ("scorer", "verifier"):
        key = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": role}).json()
        assert db_client.get(url, headers={"Authorization": "Bearer " + key["api_key"]}).status_code == 403
    _, foreign = tenant(db_client)
    assert db_client.get(url, headers=foreign).status_code == 404


def test_signed_cursor_scope_and_entitlement_on_every_page(
    db_client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch, sample_space_config: dict,
) -> None:
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    _plan(engine, tid, "pro")
    url = f"/v1/spaces/{sid}/ledger"
    for _ in range(2):
        score(db_client, owner, sid)
    body = db_client.get(url, headers=owner, params={"limit": 1}).json()
    assert body["items"][0]["factors"] == [0.5]
    descending = db_client.get(url, headers=owner, params={"limit": 1, "newest_first": True}).json()
    assert descending["items"][0]["event_id"] != body["items"][0]["event_id"]
    last = db_client.get(url, headers=owner, params={"cursor": descending["next_cursor"], "newest_first": True}).json()
    assert last["items"] == body["items"] and last["next_cursor"] is None
    assert db_client.get(url, headers=owner, params={"cursor": descending["next_cursor"]}).status_code == 400
    cursor = body["next_cursor"]
    other_sid = db_client.post("/v1/spaces", headers=owner, json=sample_space_config).json()["id"]
    other_tid, other_owner = tenant(db_client)
    _plan(engine, other_tid, "pro")
    foreign_sid = space(db_client, other_owner)
    for target, headers in ((other_sid, owner), (foreign_sid, other_owner)):
        assert db_client.get(f"/v1/spaces/{target}/ledger", headers=headers,
                             params={"cursor": cursor}).status_code == 400
    for bad in ("bad.cursor", cursor + "=", cursor[:-1], "", "a.b.c"):
        assert db_client.get(url, headers=owner, params={"cursor": bad}).status_code == 400
    _plan(engine, tid, "free")
    assert db_client.get(url, headers=owner, params={"cursor": cursor}).status_code == 403
    _plan(engine, tid, "pro")
    monkeypatch.delenv("CURSOR_SIGNING_KEY")
    assert db_client.get(url, headers=owner).status_code == 200
    assert db_client.get(url, headers=owner, params={"cursor": cursor}).status_code == 200


def test_effective_entitlement_across_month_boundary(db_client: TestClient, engine: Engine) -> None:
    tid, owner = tenant(db_client)
    url = f"/v1/spaces/{space(db_client, owner)}/ledger"
    month = datetime.now(timezone.utc).date().replace(day=1)
    with engine.begin() as conn:
        conn.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid)
                     .values(plan="pro", month=(month - timedelta(days=1)).replace(day=1)))
    assert db_client.get(url, headers=owner).status_code == 200
    with engine.begin() as conn:
        conn.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tid)
                     .values(pending_plan="free", effective_at=datetime.now(timezone.utc)))
    assert db_client.get(url, headers=owner).status_code == 403


def test_snapshot_excludes_later_equal_and_regressing_writes(
    db_client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch,
) -> None:
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    _plan(engine, tid, "pro")
    url = f"/v1/spaces/{sid}/ledger"
    now = datetime.now(timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(flows, "datetime", Clock)
    ids = iter(UUID(int=i) for i in (1, 5, 9, 7, 3))
    monkeypatch.setattr(flows, "uuid4", lambda: next(ids))
    first = score(db_client, owner, sid)
    now += timedelta(seconds=10)
    middle = score(db_client, owner, sid)
    last = score(db_client, owner, sid)
    page = db_client.get(url, headers=owner, params={"limit": 1}).json()
    assert page["items"][0]["event_id"] == first["receipt_id"]
    equal = score(db_client, owner, sid)
    now -= timedelta(seconds=5)
    regressed = score(db_client, owner, sid)
    sql = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if "FROM ledger_events" in statement:
            sql.append((statement, parameters))

    assert isinstance(db_client.app, FastAPI)
    async_engine = db_client.app.state.store.engine.sync_engine
    event.listen(async_engine, "before_cursor_execute", capture)
    try:
        rest = db_client.get(url, headers=owner, params={"cursor": page["next_cursor"], "limit": 2}).json()
    finally:
        event.remove(async_engine, "before_cursor_execute", capture)
    assert [e["event_id"] for e in rest["items"]] == [middle["receipt_id"], last["receipt_id"]]
    assert rest["next_cursor"] is None
    assert len(sql) == 1
    statement, params = sql[0]
    assert "LIMIT" in statement and 3 in params
    with engine.connect() as conn:
        plan = conn.exec_driver_sql("EXPLAIN QUERY PLAN " + statement, params)
        assert any("SEARCH ledger_events USING INDEX ledger_page" in row[-1] for row in plan)
    fresh = db_client.get(url, headers=owner).json()["items"]
    assert [e["event_id"] for e in fresh] == [r["receipt_id"] for r in (first, regressed, middle, equal, last)]


def test_migrate_populated_006_and_append_mixed_zdr_events(db_client: TestClient, engine: Engine) -> None:
    config = Config("alembic.ini")
    tid, owner = tenant(db_client, zdr=True)
    sid = space(db_client, owner)
    _plan(engine, tid, "pro")
    receipt = score(db_client, owner, sid)["receipt_id"]
    with engine.connect() as conn:
        ref, scored_at = conn.execute(select(decisions.c.reference_id, decisions.c.scored_at)
                                      .where(decisions.c.receipt_id == receipt)).one()
    pending = _verify(db_client, tid, owner, sid, receipt, ref, state="pending")
    assert pending.status_code == 200
    # Independent source PKs can coincide; kind is the third key of the seek.
    with engine.begin() as conn:
        conn.execute(update(observations).where(observations.c.receipt_id == receipt)
                     .values(id=receipt, verified_at=scored_at))
    command.downgrade(config, "006_checkout_intents")
    with engine.connect() as conn:
        assert conn.execute(select(monthly_usage.c.plan).where(
            monthly_usage.c.tenant_id == tid)).scalar_one() == "builder"
    command.upgrade(config, "head")
    url = f"/v1/spaces/{sid}/ledger"
    first = db_client.get(url, headers=owner, params={"limit": 1}).json()
    assert first["items"][0]["event_id"] == receipt
    assert _verify(db_client, tid, owner, sid, receipt, ref).status_code == 200
    second = db_client.get(url, headers=owner, params={"cursor": first["next_cursor"]}).json()
    assert second["next_cursor"] is None
    assert [i["data"] for i in second["items"]] == [pending.json()]
    fresh = db_client.get(url, headers=owner).json()["items"]
    assert [entry["kind"] for entry in fresh] == ["score", "verification", "verification"]
    assert all(entry["reference_id"] == ref and "factors" not in entry for entry in fresh)
