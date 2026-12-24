"""Tenant-wide admission, effective plans and bounded safety queries."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import event, func, insert, select, update

from jm_hosted.db.models import (api_keys, audit_operations, billing_accounts, deliveries,
                                 rate_windows, webhook_configs)
from jm_hosted.safety.audit import GENESIS, digest, verify
from dakshineshwari_common.audit import metadata_hash
from tests.p3_helpers import score, space, tenant
from tests.test_scoring_scale import _sql
from tests.test_webhooks import create, public_dns

OPERATOR = {"Authorization": "Bearer test-operator"}


def set_plan(client, tid, plan):
    response = client.post("/v1/admin/set-tier", headers=OPERATOR, json={"tenant_id": tid, "plan": plan})
    assert response.status_code == 200


@pytest.mark.parametrize("plan,limit", [("free", 10), ("starter", 100), ("pro", 1000),
                                         ("business", 5000), ("enterprise", 5000)])
def test_shared_last_slot_across_keys(db_client, monkeypatch, plan, limit):
    from jm_hosted.middleware import auth
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    class Clock:
        @staticmethod
        def now(tz):
            return now
    monkeypatch.setattr(auth, "datetime", Clock)
    tid, owner = tenant(db_client)
    set_plan(db_client, tid, plan)
    second = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"}).json()
    store = db_client.app.state.store
    async def reserve():
        async with store.sessions.begin() as session:
            await session.execute(update(rate_windows).where(
                rate_windows.c.tenant_id == tid, rate_windows.c.minute == now).values(used=limit - 1))
    db_client.portal.call(reserve)
    def request(headers):
        return db_client.get("/v1/spaces", headers=headers).status_code
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(request, [owner, {"Authorization": "Bearer " + second["api_key"]}]))
    assert sorted(results) == [200, 429]
    assert request(owner) == 429


@pytest.mark.parametrize("past_due", [False, True])
def test_effective_policy_across_all_views(db_client, past_due, monkeypatch):
    tid, owner = tenant(db_client)
    set_plan(db_client, tid, "business")
    sid = space(db_client, owner)
    public_dns(monkeypatch)
    hook = create(db_client, owner, sid)
    store = db_client.app.state.store
    async def change():
        async with store.sessions.begin() as session:
            values: dict[str, object] = (dict(account_status="past_due") if past_due else
                      dict(pending_plan="free", effective_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tid).values(**values))
    db_client.portal.call(change)
    plan = "business" if past_due else "free"
    assert db_client.get("/v1/usage", headers=owner).json()["plan"] == plan
    admin = db_client.get(f"/v1/tenants/{tid}/usage", headers=owner).json()
    assert (admin["plan"], admin["spaces_used"]) == (plan, 1)
    base = f"/v1/spaces/{sid}"
    assert db_client.get(base + "/jev", headers=owner).status_code == (200 if past_due else 403)
    for suffix in ("/ledger", "/webhooks"):
        assert db_client.get(base + suffix, headers=owner).status_code == (402 if past_due else 403)
    assert db_client.get(base + "/jev/report", headers=owner).status_code == (200 if past_due else 403)
    assert db_client.delete(base + "/webhooks/" + hook["id"], headers=owner).status_code == 200


def test_ledger_chain_boundary_corruption(db_client):
    tid, _ = tenant(db_client)
    store = db_client.app.state.store
    async def exercise():
        async with store.sessions.begin() as session:
            previous = await session.scalar(select(audit_operations.c.digest).where(audit_operations.c.tenant_id == tid))
            rows = []
            now = datetime.now(timezone.utc)
            for seq in range(2, 519):
                following = digest(previous, tid, "SCORE", now, metadata_hash(None))
                rows.append(dict(tenant_id=tid, seq=seq, occurred_at=now, operation="SCORE",
                                 previous_digest=previous, digest=following))
                previous = following
            await session.execute(insert(audit_operations), rows)
        reads = []
        def capture(conn, cursor, sql, params, ctx, many):
            if sql.startswith("SELECT") and "FROM audit_operations" in sql:
                reads.append(sql.upper())
        event.listen(store.engine.sync_engine, "before_cursor_execute", capture)
        try:
            async with store.sessions.begin() as session:
                assert await verify(session, tid, expected_head=previous)
                assert len(reads) == 4 and all("LIMIT" in sql for sql in reads)
                await session.execute(update(audit_operations).where(
                    audit_operations.c.tenant_id == tid, audit_operations.c.seq == 257).values(previous_digest=GENESIS))
                assert not await verify(session, tid)
        finally:
            event.remove(store.engine.sync_engine, "before_cursor_execute", capture)
    db_client.portal.call(exercise)


def test_journal_checked_after_product_checkout(db_client, monkeypatch):
    _, headers = tenant(db_client)
    store = db_client.app.state.store
    active = []
    def checked_out(*_):
        active.append(1)
    def checked_in(*_):
        active.pop()
    async def blocked(tenant_id):
        assert not active
        return True
    event.listen(store.engine.sync_engine, "checkout", checked_out)
    event.listen(store.engine.sync_engine, "checkin", checked_in)
    monkeypatch.setattr(store.journal, "requested", blocked)
    try:
        assert db_client.get("/v1/usage", headers=headers).status_code == 401
    finally:
        event.remove(store.engine.sync_engine, "checkout", checked_out)
        event.remove(store.engine.sync_engine, "checkin", checked_in)


@pytest.mark.parametrize("field", ["oracle_policy", "evidence_id"])
def test_persisted_identifiers_are_screened(db_client, field, sample_space_config):
    _, headers = tenant(db_client)
    private = "contact@example.test"
    if field == "oracle_policy":
        response = db_client.post("/v1/spaces", headers=headers, json={**sample_space_config, field: private})
    else:
        sid = space(db_client, headers)
        receipt = score(db_client, headers, sid)
        response = db_client.post(f"/v1/spaces/{sid}/verify", headers=headers,
            json={"receipt_id": receipt["receipt_id"], field: private, "executed_action": receipt["action"],
                  "observed_at": datetime.now(timezone.utc).isoformat()})
    assert response.status_code == 422 and private not in response.text


def test_operator_header_denied_consistently(db_client):
    headers = [(b"authorization", b"Bearer invalid-\xff")]
    assert db_client.get("/v1/admin/logs", headers=headers).status_code == 403
    assert db_client.post("/v1/tenants", headers=headers, json={"email": "operator@example.test"}).status_code == 401
    assert db_client.post("/v1/admin/set-tier", headers=headers,
                          json={"tenant_id": str(uuid4()), "plan": "pro"}).status_code == 401


def test_drain_limits_and_raw_projection(db_client):
    from jm_hosted.routers.admin import DRAIN_MAX_BYTES, DRAIN_MAX_ROWS
    row = {"timestamp": "2026-12-01T12:00:00Z", "message": "ok", "severity": "INFO",
           "attrs": {"service": "svc", "private": "secret"}, "private": "secret"}
    url = "/v1/admin/log-drain"
    assert db_client.post(url, content=b" " * (DRAIN_MAX_BYTES + 1)).status_code == 413
    assert db_client.post(url, json=[row] * (DRAIN_MAX_ROWS + 1)).status_code == 413
    assert db_client.post(url, json=[{**row, "message": "a" * 16385}]).status_code == 422
    assert db_client.get("/v1/admin/logs", headers=OPERATOR).json() == []
    assert db_client.post(url, json=[row]).status_code == 200
    entry, = db_client.get("/v1/admin/logs", headers=OPERATOR).json()
    assert entry["raw"] == {"timestamp": row["timestamp"]} and entry["service"] == "svc"
    assert db_client.get("/v1/admin/logs?since=2025-01-01&until=2026-01-01", headers=OPERATOR).status_code == 422


def test_space_and_hook_pages(db_client, monkeypatch, sample_space_config):
    tid, owner = tenant(db_client)
    set_plan(db_client, tid, "pro")
    spaces = [db_client.post("/v1/spaces", headers=owner,
              json={**sample_space_config, "name": f"site-{i}"}).json()["id"] for i in range(3)]
    public_dns(monkeypatch)
    hooks = [create(db_client, owner, spaces[0])["id"] for _ in range(3)]
    for url, ids in [("/v1/spaces", spaces), (f"/v1/spaces/{spaces[0]}/webhooks", hooks)]:
        params = {"limit": 1}
        found = []
        for _ in ids:
            page = db_client.get(url, params=params, headers=owner).json()
            item, = page["items"]
            found.append(item["id"])
            params["cursor"] = page["next_cursor"]
        assert found == sorted(ids) and params["cursor"] is None


def test_canonical_operator_provision(db_client):
    url = "/v1/tenants"
    assert db_client.post(url, headers=OPERATOR, json={"email": " Mixed@Example.Test "}).status_code == 201
    assert db_client.post(url, headers=OPERATOR, json={"email": "mixed@example.test"}).status_code == 409


def test_delayed_final_is_counted_without_training(db_client):
    """A late final is recorded and counted exactly once. Only receipts in the
    most recent 100 category issuances can train the scorer, even with an open gate.
    """
    from jm_hosted.db.models import decisions, observations, spaces
    _, owner = tenant(db_client)
    sid = space(db_client, owner)
    issued = score(db_client, owner, sid)
    store = db_client.app.state.store
    receipt = issued["receipt_id"]
    async def fill_window():
        now = datetime.now(timezone.utc)
        async with store.sessions.begin() as session:
            original = dict((await session.execute(select(decisions).where(
                decisions.c.receipt_id == receipt))).mappings().one())
            await session.execute(update(decisions).where(decisions.c.receipt_id == receipt)
                                  .values(scored_at=now - timedelta(days=31)))
            recent, confirmed = [], []
            for i in range(100):
                identity = str(uuid4())
                when = now - timedelta(seconds=101-i)
                recent.append({**original, "receipt_id": identity, "request_key": str(uuid4()), "scored_at": when})
                confirmed.append(dict(id=str(uuid4()), receipt_id=identity, verdict="CONFIRM",
                    evidence_id="sample", evidence_hash="fixture", observed_at=when, verified_at=now,
                    executed_action=issued["action"], resolved_action=issued["action"], oracle_version="fixture",
                    evidence_source="reported", response={}))
            await session.execute(insert(decisions), recent)
            await session.execute(insert(observations), confirmed)
            return await session.scalar(select(spaces.c.scorer_runtime).where(spaces.c.id == sid))
    before = db_client.portal.call(fill_window)
    base = f"/v1/spaces/{sid}"
    gate = db_client.get(base + "/gate", headers=owner).json()["categories"][0]
    assert gate["status"] == "OPEN" and gate["verified"] == 100
    body = {"receipt_id": receipt, "executed_action": issued["action"], "evidence_id": "late-outcome",
            "observed_at": datetime.now(timezone.utc).isoformat()}
    first = db_client.post(base + "/verify", headers=owner, json=body)
    assert first.status_code == 200, first.text
    result = first.json()
    assert result["verdict"] == "CONFIRM" and result["learned"] is False and result["gate"] == gate
    assert result["revision"] == issued["revision"]
    assert db_client.post(base + "/verify", headers=owner, json=body).json() == result
    assert db_client.get("/v1/usage", headers=owner).json()["verified"] == 1
    async def persisted():
        async with store.sessions() as session:
            count = await session.scalar(select(func.count()).select_from(observations).where(
                observations.c.receipt_id == receipt))
            runtime = await session.scalar(select(spaces.c.scorer_runtime).where(spaces.c.id == sid))
            return count, runtime
    assert db_client.portal.call(persisted) == (1, before)


def test_matching_hooks_batched_without_reading_secrets(db_client):
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    store = db_client.app.state.store
    receipt = score(db_client, owner, sid)
    async def configure():
        async with store.sessions.begin() as session:
            await session.execute(insert(webhook_configs), [
                dict(id=str(uuid4()), space_id=sid, url="https://example.test/hook",
                     secret_ciphertext=b"test", active=(i != 7), events=["OVERRIDE" if i == 8 else "CONFIRM"])
                for i in range(9)])
    db_client.portal.call(configure)
    body = {"receipt_id": receipt["receipt_id"], "executed_action": receipt["action"], "evidence_id": "delivery",
            "observed_at": datetime.now(timezone.utc).isoformat()}
    def verify_receipt():
        response = db_client.post(f"/v1/spaces/{sid}/verify", headers=owner, json=body)
        assert response.status_code == 200, response.text
    queries = _sql(db_client, verify_receipt)
    inserts = [q for q in queries if q.startswith("INSERT INTO DELIVERIES")]
    assert len(inserts) == 1
    assert all("SECRET_CIPHERTEXT" not in q for q in queries if "FROM WEBHOOK_CONFIGS" in q)
    verify_receipt()
    async def total():
        async with store.sessions() as session:
            return await session.scalar(select(func.count()).select_from(deliveries))
    assert db_client.portal.call(total) == 7


def test_migration_018_combines_existing_key_minutes(migrated_url):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from jm_hosted.db.models import tenants
    config = Config("alembic.ini")
    command.downgrade(config, "017_billing_reconciliation")
    engine = create_engine(migrated_url)
    try:
        owner = str(uuid4())
        keys = [str(uuid4()), str(uuid4())]
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        with engine.begin() as con:
            con.execute(insert(tenants).values(id=owner, email="mixed@Example.test", zdr=False))
            for key, used in zip(keys, (25, 35)):
                con.execute(insert(api_keys).values(id=key, tenant_id=owner, key_hash=key, role="scorer"))
                con.execute(text("INSERT INTO rate_windows(key_id, minute, used) VALUES (:key, :minute, :n)"),
                            {"key": key, "minute": now, "n": used})
        command.upgrade(config, "head")
        with engine.connect() as con:
            assert con.execute(select(rate_windows.c.tenant_id, rate_windows.c.used)).one() == (owner, 60)
            assert con.scalar(select(tenants.c.email)) == "mixed@example.test"
        command.downgrade(config, "017_billing_reconciliation")
        with engine.connect() as con:
            assert con.scalar(text("SELECT SUM(used) FROM rate_windows")) == 60
    finally:
        engine.dispose()


def test_rate_maintenance_purges_only_one_expired_page(db_client):
    from jm_hosted.db.models import public_rate_windows
    from jm_hosted.worker import prune_rate_windows
    tid, _ = tenant(db_client)
    store = db_client.app.state.store
    recent = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    start = recent - timedelta(days=5)
    async def exercise():
        async with store.sessions.begin() as session:
            minutes = [start + timedelta(minutes=i) for i in range(1003)] + [recent]
            await session.execute(insert(rate_windows), [
                dict(tenant_id=tid, minute=m, used=1) for m in minutes])
            await session.execute(insert(public_rate_windows), [
                dict(route="/signup", ip_hash="example", minute=m, used=1) for m in minutes])
        for expected in (4, 1):
            await prune_rate_windows(store, recent, max_batches=1)
            async with store.sessions() as session:
                for table in (rate_windows, public_rate_windows):
                    assert await session.scalar(select(func.count()).select_from(table)) == expected
                    assert await session.scalar(select(table.c.used).where(table.c.minute == recent)) == 1
    db_client.portal.call(exercise)


def test_log_search_literal_and_page_ties(db_client):
    body = [{"timestamp": "now", "message": text, "severity": "INFO", "attrs": {}}
            for text in ("100%", "1000", "start")]
    db_client.post("/v1/admin/log-drain", json=body).raise_for_status()
    url = "/v1/admin/logs"
    exact = db_client.get(url, headers=OPERATOR, params={"search": "%"}).json()
    assert [row["message"] for row in exact] == ["100%"]
    first = db_client.get(url, headers=OPERATOR, params={"limit": 2}).json()
    second = db_client.get(url, headers=OPERATOR, params={"limit": 2, "before_id": first[-1]["id"]}).json()
    assert [row["message"] for row in first + second] == ["start", "1000", "100%"]


def test_verification_replay_uses_instant(db_client):
    _, owner = tenant(db_client)
    sid = space(db_client, owner)
    receipt = score(db_client, owner, sid)
    now = datetime.now(timezone.utc)
    body = {"receipt_id": receipt["receipt_id"], "executed_action": receipt["action"], "evidence_id": "instant",
            "observed_at": now.astimezone(timezone(timedelta(hours=5))).isoformat()}
    url = f"/v1/spaces/{sid}/verify"
    first = db_client.post(url, headers=owner, json=body)
    first.raise_for_status()
    assert db_client.post(url, headers=owner, json={**body, "observed_at": now.isoformat()}).json() == first.json()


def test_configured_drain_credential_precedes_body_parsing(db_client, monkeypatch):
    monkeypatch.setenv("JM_LOG_DRAIN_TOKEN", "internal-fixture")
    url = "/v1/admin/log-drain"
    assert db_client.post(url, content=b"bad json").status_code == 403
    assert db_client.post(url, json=[], headers={"X-JM-Drain-Token": "internal-fixture"}).status_code == 200


def test_space_validates_role_before_building_scorer(db_client, monkeypatch, sample_space_config):
    from jm_hosted.routers import spaces
    from jm_hosted.storage import flows
    tid, owner = tenant(db_client)
    key = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"}).json()
    scorer = {"Authorization": "Bearer " + key["api_key"]}
    calls = []
    original = spaces.build_scorer
    def build(config):
        calls.append(config.name)
        return original(config)
    monkeypatch.setattr(spaces, "build_scorer", build)
    monkeypatch.setattr(flows, "build_scorer", build)
    url = "/v1/spaces"
    assert db_client.post(url, headers=scorer, json=sample_space_config).status_code == 403
    assert calls == []
    assert db_client.post(url, headers=owner, json=sample_space_config).status_code == 201
    assert calls == [sample_space_config["name"]]


def test_quota_response_on_prefixed_router(db_client):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from jm_hosted.db.models import monthly_usage
    from jm_hosted.middleware.auth import authenticate
    from jm_hosted.routers import score as scorer
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    store = db_client.app.state.store
    async def exhaust():
        async with store.sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(scored=10000))
    db_client.portal.call(exhaust)
    prefixed = FastAPI()
    prefixed.state = db_client.app.state
    prefixed.include_router(scorer.router, prefix="/jm/v1")
    @prefixed.middleware("http")
    async def admit(request, call_next):
        failure = await authenticate(request, store)
        return failure if failure is not None else await call_next(request)
    with TestClient(prefixed) as client:
        response = client.post(f"/jm/v1/spaces/{sid}/score",
            headers={**owner, "Idempotency-Key": str(uuid4())},
            json={"reference": {"reference_id": "receipt"}, "category": "routine", "factors": {"age": 0.5}})
    assert response.status_code == 429
    assert response.json()["upgrade_url"] == "/jm/brain/#pricing"


def test_gate_reads_issuance_and_outcome_in_one_statement(db_client):
    _, owner = tenant(db_client)
    sid = space(db_client, owner)
    score(db_client, owner, sid)
    def get_gate():
        result = db_client.get(f"/v1/spaces/{sid}/gate", headers=owner)
        result.raise_for_status()
        assert result.json()["categories"][0]["verified"] == 0
    statements = _sql(db_client, get_gate)
    window, = [sql for sql in statements if "FROM DECISIONS" in sql or "FROM OBSERVATIONS" in sql]
    assert "FROM DECISIONS" in window and "FROM OBSERVATIONS" in window and "LIMIT" in window
    assert "SCORE_RESPONSE" not in window and "FACTORS" not in window
