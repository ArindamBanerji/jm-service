"""Regression tests for the security guards identified by the v3.7 sweep."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from jm_hosted._typing import Request
from jm_hosted.agents import router as agent_router
from jm_hosted.agents.models import AgentCreate
from jm_hosted.agents.storage import AgentError, AgentPermissionError, AgentRegistry
from jm_hosted.conservation import actor_api, api as conservation, budget, partitions
from jm_hosted.db.models import api_keys
from tests.p3_helpers import space, tenant
from tests.test_propagation import Graph, graph as graph


def request_for(client: TestClient, tid: str, *, key: str = "", role: str = "owner",
                headers: dict[str, str] | None = None) -> Request:
    """Supply the principal that middleware passes to a separately callable guard."""
    return Request({"type": "http", "method": "GET", "path": "/", "app": client.app,
                    "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
                    "state": {"tenant_id": tid, "key_id": key, "key_role": role}})


@contextmanager
def refused(status: int, detail: str) -> Iterator[None]:
    with pytest.raises(HTTPException) as captured:
        yield
    assert (captured.value.status_code, captured.value.detail) == (status, detail)


def test_agent_capacity_preserves_existing_registry() -> None:
    registry = AgentRegistry()
    for n in range(64):
        registry.register("tenant", "space", AgentCreate(f"Agent {n}"))
    with pytest.raises(AgentError, match="agent limit exceeded"):
        registry.register("tenant", "space", AgentCreate("Overflow"))
    assert len(registry.list("tenant", "space")) == 64


def test_agent_credential_binding_is_scoped_and_immutable() -> None:
    registry = AgentRegistry()
    a, b = (registry.register("t", "s", AgentCreate(name)).agent_id for name in ("first", "second"))
    with pytest.raises(AgentPermissionError, match="another tenant"):
        registry.bind_key("t", "s", a, "key", key_tenant_id="other")
    with pytest.raises(AgentError, match="invalid credential role"):
        registry.bind_key("t", "s", a, "key", role="owner")
    registered = registry.bind_key("t", "s", a, "key")
    with pytest.raises(AgentError, match="already bound"):
        registry.bind_key("t", "s", b, "key")
    assert registry.authenticate("t", "s", "key", a) == registered


def test_agent_scoring_does_not_confer_write_or_review(client: TestClient) -> None:
    with refused(403, "Owner role required"):
        agent_router._owner(request_for(client, "t", role="verifier"))
    registry = AgentRegistry()
    a = registry.register("t", "s", AgentCreate("first", allowed_categories=("claims",)))
    scorer = registry.bind_key("t", "s", a.agent_id, "key")
    with pytest.raises(AgentPermissionError, match="writer capability"):
        registry.authorize(scorer, category="claims", write=True)
    with pytest.raises(AgentPermissionError, match="gate is self-scoped"):
        registry.gate(scorer, agent_id=uuid4(), category="claims")
    actions = ("a", "b")
    with pytest.raises(AgentError, match="receipt not found"):
        registry.verify(scorer, uuid4(), actual_action="a", actions=actions)
    receipt = registry.issue(scorer, category="claims", entity_type=None, factors=[0.2],
                             actions=actions, epoch=0, map_revision=0, prior=[[0.1], [0.8]], prior_identity="seed")
    with pytest.raises(AgentPermissionError, match="verifier capability"):
        registry.verify(scorer, receipt.receipt_id, actual_action="a", actions=actions)
    assert not registry.receipts[receipt.receipt_id].finalized


@pytest.mark.asyncio
async def test_agent_registration_requires_feature_scope_and_retention(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    tid, owner = tenant(db_client, zdr=True)
    sid = UUID(space(db_client, owner))
    req = request_for(db_client, tid)
    st = req.app.state
    with refused(404, "Agent service unavailable"):
        actor_api.context(req)
    monkeypatch.setattr(st, "settings", st.settings.model_copy(update={"jm_v3_agents": True}))
    body = actor_api.AgentBody(name="reviewer", allowed_categories=("routine",))
    with refused(422, "Invalid agent scope"):
        actor_api.validate(body.model_dump(), {"categories": []})
    with refused(403, "Agent storage unavailable for ZDR"):
        await actor_api.register(sid, body, req)
    assert (await actor_api.listing(sid, req))["items"] == []


@pytest.mark.asyncio
async def test_actor_binding_checks_role_category_and_reassignment(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_brain import create
    case = create(db_client, monkeypatch, durable=True)
    tid, owner, sid = case.tenant, case.headers, UUID(case.sid)
    req = request_for(db_client, tid)
    st = req.app.state
    monkeypatch.setattr(st, "settings", st.settings.model_copy(update={"jm_v3_agents": True}))
    actor = await actor_api.register(sid, actor_api.AgentBody(name="reviewer", allowed_categories=("routine",)), req)
    aid = UUID(str(actor["agent_id"]))
    issued = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"})
    assert issued.status_code == 201
    kid = issued.json()["key_id"]
    with refused(403, "Credential role or scope mismatch"):
        await actor_api.bind(sid, aid, actor_api.CredentialBody(key_id=kid, role="verifier"), req)
    binding = actor_api.CredentialBody(key_id=kid)
    await actor_api.bind(sid, aid, binding, req)
    with refused(409, "Credential already bound"):
        await actor_api.bind(sid, aid, binding, req)
    async with st.store.sessions() as session:
        with refused(404, "Category unavailable"):
            await actor_api.readable(session, req, tid, str(sid), str(aid), "absent")
        with refused(403, "Credential outside authorized scope"):
            await partitions.actor(session, tid, str(sid), kid, str(aid), "routine", enabled=True, verify=True)
        with refused(403, "Agent category unavailable"):
            await partitions.actor(session, tid, str(sid), kid, str(aid), "absent", enabled=True)
        assert await partitions.actor(session, tid, str(sid), kid, str(aid), "routine", enabled=True)
    from jm_hosted.routers.brain import _reader
    reader = request_for(db_client, tid, key=kid, role="scorer")
    with refused(403, "Category outside authorized partition"):
        async with _reader(reader, tid, sid, "urgent"):
            pytest.fail("A private category was exposed")


@pytest.mark.asyncio
async def test_conservation_grants_recheck_both_live_owner_keys(db_client: TestClient) -> None:
    tid, _ = tenant(db_client)
    req = request_for(db_client, tid, headers={"X-JM-Operator-Token": "test-operator"})
    async with req.app.state.store.sessions() as session:
        owner_key = await session.scalar(select(api_keys.c.id).filter_by(tenant_id=tid, role="owner"))
        with refused(404, "Tenant unavailable"):
            await budget.locked(session, str(uuid4()))
    with refused(403, "Tenant owner required"):
        await conservation.grant_owner(uuid4(), uuid4(), req)
    with refused(403, "Active owner key required"):
        await conservation.grant_owner(UUID(tid), uuid4(), req)
    req.state.key_id = owner_key
    with refused(404, "Active owner key unavailable"):
        await conservation.grant_owner(UUID(tid), uuid4(), req)
    with refused(404, "Tenant unavailable"):
        await conservation.configure(uuid4(), Mock(), req, uuid4(), 0)


def test_google_missing_credentials_or_refresh_token_response(monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted.connectors.google_calendar import GoogleCalendarConnector
    from tests.test_google_calendar_connector import FakeResponse
    monkeypatch.delenv("GOOGLE_CALENDAR_CREDENTIALS", raising=False)
    with pytest.raises(ValueError, match="live mode requires"):
        GoogleCalendarConnector(mode="live")
    conn = GoogleCalendarConnector(mode="mock")
    monkeypatch.setattr(conn, "_decrypt_refresh_token", lambda: "fixture")
    post = Mock(return_value=FakeResponse(200, {}))
    monkeypatch.setattr("jm_hosted.connectors.google_calendar.requests.post", post)
    with pytest.raises(RuntimeError, match="no access token"):
        conn._refresh_access_token()
    assert conn._access_token is None and post.call_count == 1


def test_google_expired_sync_cursor_restarts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted.connectors.google_calendar import GoogleCalendarConnector
    conn = GoogleCalendarConnector(mode="mock")
    conn._sync_token = "expired"
    fetch = Mock(side_effect=[RuntimeError("sync token expired"), {"items": [{"id": "fresh"}], "nextSyncToken": "next"}])
    monkeypatch.setattr(conn, "_request_json", fetch)
    assert conn._poll_live(None, 10) == [{"id": "fresh"}]
    assert fetch.call_args_list[0].args[0]["syncToken"] == "expired"
    assert "syncToken" not in fetch.call_args_list[1].args[0] and conn._sync_token == "next"


def test_slack_revoked_bot_is_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted.connectors.slack import SlackConnector, SlackAuthError
    from tests.test_slack_connector import FakeResponse
    get = Mock(return_value=FakeResponse(body={"ok": False, "error": "token_revoked"}))
    monkeypatch.setattr("jm_hosted.connectors.slack.requests.get", get)
    with pytest.raises(SlackAuthError, match="token_revoked"):
        SlackConnector(bot_token="xoxb-test", channels=["C1"]).poll()
    assert get.call_count == 1


def test_operational_log_bounds_and_scoped_views() -> None:
    from jm_hosted.logging_handler import PostgresLogHandler
    from jm_hosted.middleware.request_log import RequestLogBuffer, RequestLogEntry
    with pytest.raises(ValueError, match="limits must be positive"):
        PostgresLogHandler(Mock(), capacity=0)
    log = RequestLogBuffer(2)
    for name in ("one", "two"):
        log.append(RequestLogEntry(datetime.now(timezone.utc), "GET", "/", 200, 0.0, name))
    assert [r.tenant_id for r in log.recent()] == ["two", "one"]
    assert [r.tenant_id for r in log.recent("one")] == ["one"]


@pytest.mark.asyncio
async def test_rate_exemption_leaves_all_three_buckets_empty(client: TestClient) -> None:
    from jm_hosted.routers import entities, events, counterfactual
    req = request_for(client, "t")
    for exempt in (True, False):
        req.state.rate_limit_exempt = exempt
        await counterfactual._enforce_rate_limit(req, "t")
        entities._reserve_memory_write(req, "t")
        events._enforce_rate_limit(req, "t", datetime.now(timezone.utc))
        assert sum(v for (tenant_id, _), v in req.app.state.entity_write_windows.items() if tenant_id == "t") == int(not exempt)
        assert ("t" in req.app.state.counterfactual_rate_windows) is (not exempt)
        assert ("t" in getattr(req.app.state, "event_rate_windows", {})) is (not exempt)


@pytest.mark.asyncio
async def test_fence_stops_retired_subject_and_passes_public_db_request(client: TestClient, db_client: TestClient) -> None:
    from jm_hosted.middleware.fence import check
    sid = uuid4()
    app = cast(Any, client.app)
    app.state.retired_entity_keys = {("t", sid)}
    req = Request({"app": app, "type": "http", "method": "POST", "path": "/v1/spaces/s/score",
                   "state": {"tenant_id": "t"}}, receive=AsyncMock(return_value={
                       "type": "http.request", "body": ('{"entity_id":"' + str(sid) + '"}').encode()}))
    result = await check(req)
    assert result is not None and result.status_code == 410 and b"erasure_fence" in result.body
    public = request_for(db_client, "")
    del public.state.tenant_id
    assert await check(public) is None


@pytest.mark.asyncio
async def test_missing_tenant_has_no_audit_or_legacy_seal(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted.safety import audit
    from jm_hosted.storage.seal_legacy import seal_legacy
    store = cast(Any, db_client.app).state.store
    async with store.sessions() as session:
        with pytest.raises(LookupError, match="Tenant not found"):
            await audit.append(session, str(uuid4()), "KEY_CREATE", following=("TIER_CHANGE", "free"))
    monkeypatch.delenv("ZDR_MASTER_KEY", raising=False)
    with pytest.raises(ValueError, match="Configure ZDR_MASTER_KEY"):
        await seal_legacy(store)


@pytest.mark.asyncio
async def test_key_revocation_and_activation_recheck_live_binding(db_client: TestClient) -> None:
    from jm_hosted.routers.admin import revoke_key
    tid, owner = tenant(db_client)
    req = request_for(db_client, tid)
    with refused(404, "Key not found"):
        await revoke_key(UUID(tid), uuid4(), req)
    assert not await req.app.state.store.activate_registration(tid, str(uuid4()))
    assert db_client.get("/v1/usage", headers=owner).status_code == 200


def test_superseded_registration_cannot_issue_usable_key(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_signup import _mail
    keys, _ = _mail(monkeypatch)
    activate = AsyncMock(return_value=False)
    monkeypatch.setattr(cast(Any, db_client.app).state.store, "activate_registration", activate)
    result = db_client.post("/v1/auth/register", json={"email": "new@example.test"})
    assert result.status_code == 409 and result.json()["detail"] == "Registration superseded or expired"
    assert len(keys) == 1 and activate.await_count == 1
    assert db_client.get("/v1/usage", headers={"Authorization": "Bearer " + keys[0][1]}).status_code == 401


def test_recovery_refuses_missing_wrong_and_erased_tokens(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_signup import _mail
    _, tokens = _mail(monkeypatch)
    path, email = "/v1/auth/recover", "recover@example.test"
    def confirm(token: str) -> None:
        result = db_client.post(path + "/confirm", json={"email": email, "token": token})
        assert result.status_code == 400 and result.json()["detail"] == "Invalid or expired recovery token"
        assert "api_key" not in result.json()
    confirm("unused")
    assert db_client.post("/v1/auth/register", json={"email": email}).is_success
    assert db_client.post(path, json={"email": email}).is_success
    confirm("wrong")
    monkeypatch.setattr(cast(Any, db_client.app).state.store.journal, "requested", AsyncMock(return_value=True))
    confirm(tokens[0][1])


@pytest.mark.asyncio
async def test_billing_rejects_unsigned_event_before_processing(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import BackgroundTasks
    from jm_hosted.routers import billing
    req = Request({"app": db_client.app, "type": "http", "method": "POST", "path": "/v1/billing/events",
                   "headers": []}, receive=AsyncMock(return_value={"type": "http.request", "body": b"{}"}))
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", "local-fixture")
    tasks = BackgroundTasks()
    with refused(400, "Invalid Paddle signature"):
        await billing.events(req, tasks)
    assert not tasks.tasks


def test_checkout_approval_withdrawn_during_provider_call(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted.db.models import billing_accounts
    tid, headers = tenant(db_client)
    state = cast(Any, db_client.app).state
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_fixture")
    async def withdraw(*args: Any, **kwargs: Any) -> tuple[str, str]:
        async with state.store.sessions.begin() as session:
            await session.execute(update(billing_accounts).filter_by(tenant_id=tid).values(pending_plan=None))
        return "txn_fixture", "https://checkout.example.test"
    state.paddle_gateway = SimpleNamespace(create_customer=AsyncMock(return_value="ctm_test"), create_checkout=withdraw)
    assert db_client.post(f"/v1/tenants/{tid}/plan", headers=headers, json={"plan": "pro"}).status_code == 200
    result = db_client.post(f"/v1/tenants/{tid}/checkout", headers=headers)
    assert result.status_code == 409 and result.json()["detail"] == "Paid checkout no longer approved"
    assert "checkout_url" not in result.json()


def test_billing_event_for_different_customer_has_no_effect(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from tests.test_billing_guardrails import _send_event, _account_and_batches
    tid, _ = tenant(db_client)
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
    before = asyncio.run(_account_and_batches(db_client, tid))
    event = {"event_id": str(uuid4()), "event_type": "subscription.updated",
             "occurred_at": datetime.now(timezone.utc).isoformat(),
             "data": {"customer_id": "unrelated", "custom_data": {"tenant_id": tid}, "id": "sub_fixture",
                      "items": [{"price": {"id": "pri_pro"}}]}}
    assert _send_event(db_client, monkeypatch, event).status_code == 200
    assert asyncio.run(_account_and_batches(db_client, tid)) == before


@pytest.mark.asyncio
async def test_restricted_agent_cannot_read_raw_or_linked_fields(graph: Graph) -> None:
    async with graph.sessions.begin() as session:
        await graph.seed(session, 1)
        agent = {"allowed_entity_types": ["raw", "project"], "read_fields": []}
        with refused(403, "Raw factors outside agent scope"):
            await partitions.check_inputs(session, graph.tenant, graph.space, agent, None, {"private": 1})
        snapshot = SimpleNamespace(entity_id=graph.root, dependencies=[])
        with refused(403, "Entity fields outside agent scope"):
            await partitions.check_inputs(session, graph.tenant, graph.space, agent, snapshot, {})


@pytest.mark.asyncio
async def test_journal_rejects_catalog_with_product_tables(db_client: TestClient, migrated_url: str) -> None:
    from sqlalchemy.engine import make_url
    from jm_hosted.storage.erasure import ErasureJournal
    journal = ErasureJournal(migrated_url, make_url("sqlite:///unused-product"))
    try:
        with pytest.raises(ValueError, match="Journal database contains product tables"):
            await journal.initialize()
    finally:
        await journal.engine.dispose()


@pytest.mark.asyncio
async def test_postgres_catalog_positive_prevents_journal_provisioning(tmp_path: Path) -> None:
    """Test the PostgreSQL catalog answer without running a PostgreSQL server."""
    from jm_hosted.storage.erasure import ErasureJournal
    from sqlalchemy.engine import make_url
    from contextlib import asynccontextmanager
    from collections.abc import AsyncIterator
    connection = AsyncMock()
    connection.dialect.name = "postgresql"
    connection.scalar.return_value = True
    @asynccontextmanager
    async def begin() -> AsyncIterator[Any]:
        yield connection
    journal = ErasureJournal("sqlite:///" + (tmp_path / "journal.db").as_posix(), make_url("sqlite:///separate-product"))
    native = journal.engine
    try:
        journal.engine = cast(Any, SimpleNamespace(dialect=connection.dialect, begin=begin))
        with pytest.raises(ValueError, match="Journal database contains product tables"):
            await journal.initialize()
        assert "to_regclass('jm.tenants')" in str(connection.scalar.await_args.args[0])
        connection.run_sync.assert_not_awaited()
    finally:
        await native.dispose()


def test_invalid_commitment_material_is_rejected_before_use() -> None:
    from jm_hosted.safety.zdr import compute_commitment
    from tests.test_zdr import _input
    for version, secret in ((0, b"fixture"), (1, b"")):
        with pytest.raises(ValueError, match="Invalid commitment key"):
            compute_commitment("owner", uuid4(), uuid4(), _input(), version, tenant_secret=secret, factor_order=["age"])


def test_evidence_for_another_case_cannot_adjudicate() -> None:
    from jm_hosted.scoring.oracle import Decision, TrustedEvidence, adjudicate
    from dataclasses import replace
    now = datetime.now(timezone.utc)
    issued = Decision("tenant", uuid4(), uuid4(), "case", now, "routine", (0.3,), "a", "a", 0.8)
    trusted = TrustedEvidence("tenant", issued.receipt_id, "case", "observation", now, "success", "a")
    for foreign in (replace(trusted, tenant="other"), replace(trusted, receipt_id=uuid4()), replace(trusted, reference_id="other")):
        with pytest.raises(ValueError, match="Evidence belongs to another case"):
            adjudicate(issued, foreign, "a", now)
    assert adjudicate(issued, trusted, "a", now) == ("CONFIRM", "a")
