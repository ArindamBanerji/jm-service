"""Direct behavior checks for eligibility, stale work and scoped reads."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, text, update

from jm_hosted import policy
from jm_hosted.conservation import integration
from jm_hosted.models import DreamRunCreate, DreamScheduleCreate, ScoreIn, VerifyIn
from jm_hosted.routers import chains, cohorts, dashboard, entities, entity_dream, entity_importance, expertise_policy
from jm_hosted.routers import feedback, jev, score, temporal, verify, webhooks
from jm_hosted.storage import entity_snapshot, flows
from tests.p3_helpers import tenant, space
from tests.test_expertise_policy import Desk, expertise_desk as expertise_desk
from tests.test_expertise_scan import Pilot, expertise_pilot as expertise_pilot
from tests.test_propagation import Graph, graph as graph
from tests.test_extractor_registry import Registry, registry as registry
from tests.test_security_coverage import refused, request_for


def sample() -> ScoreIn:
    return ScoreIn.model_validate(dict(reference={"reference_id": "sample"}, category="routine", factors={"age": 0.3}))


@pytest.mark.asyncio
async def test_unknown_space_reads_return_scoped_absence(desk: Desk) -> None:
    req = request_for(desk.client, desk.tenant, key=desk.key)
    sid = uuid4()
    now = datetime.now(timezone.utc)
    with refused(404, "Space not found"):
        await cohorts.history(req, desk.tenant, sid, now)
    if desk.url:
        with refused(404, "Space not found"):
            await temporal.timeline(sid, req, now - timedelta(hours=1), now, tenant=desk.tenant)
        with refused(404, "Space not found"):
            await temporal.space_diff(sid, req, now - timedelta(hours=1), now, tenant=desk.tenant)
        with refused(404, "Space not found"):
            await feedback.feedback_history(sid, req, desk.tenant, limit=5)
        async with desk.state.store.sessions() as session:
            with refused(404, "Space not found"):
                await webhooks._reserve_hook(session, desk.tenant, sid, uuid4())
    else:
        with refused(404, "Space not found"):
            await jev._jev(req, desk.tenant, sid)


@pytest.mark.asyncio
async def test_unknown_entity_cannot_read_links_or_attach_config(desk: Desk) -> None:
    req = request_for(desk.client, desk.tenant, key=desk.key)
    missing = uuid4()
    with refused(404, "Entity not found"):
        await entities.page_links(missing, "out", "parent", req, limit=5, cursor=None, tenant=desk.tenant)
    with refused(404, "Entity not found"):
        await entities.create_config(missing, entities.EntityConfigCreate(space_id=UUID(desk.sid), factor_map={}), req, desk.tenant)
    if desk.url:
        with refused(404, "Entity not found"):
            await entities.list_links(missing, req, desk.tenant)
        with refused(404, "Entity not found"):
            await entities.list_timeline(missing, req, desk.tenant, limit=5, cursor=None)
        with refused(404, "Entity not found"):
            await temporal.entity_validity(missing, req, desk.tenant)


def test_external_entity_key_cannot_be_reassigned(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    data = dict(space_id=created_space, entity_type="person", display_name="One", external_key="external")
    first = client.post("/v1/entities", headers=headers, json=data)
    assert first.status_code == 201
    duplicate = client.post("/v1/entities", headers=headers, json={**data, "display_name": "Two"})
    assert duplicate.status_code == 409 and duplicate.json()["detail"] == "Entity external key already exists"
    original = client.get("/v1/entities/" + first.json()["id"], headers=headers)
    assert original.json()["display_name"] == "One"


@pytest.mark.asyncio
async def test_disabled_features_do_not_disclose_entity_or_demand(desk: Desk) -> None:
    desk.state.entity_feature_tenants.discard(desk.tenant)
    req = request_for(desk.client, desk.tenant)
    if desk.url:
        with refused(404, "Entity features are not enabled"):
            entities._allow_persistent(req, desk.tenant)
    else:
        with refused(404, "Entity features are not enabled"):
            expertise_policy.access(req, desk.tenant)
    with refused(404, "Entity features are not enabled"):
        await entity_importance.get_importance(UUID(desk.sid), UUID(desk.eid), req, category="claims", tenant=desk.tenant)


@pytest.mark.asyncio
async def test_dream_work_must_reference_existing_rule_and_schedule(client: TestClient, created_space: str) -> None:
    sid, missing = UUID(created_space), uuid4()
    req = request_for(client, "tenant-a")
    with refused(404, "Dream rule not found"):
        await entity_dream.start_run(sid, DreamRunCreate(rule_id=missing), req, "tenant-a")
    with refused(404, "Dream rule not found"):
        await entity_dream.set_schedule(sid, DreamScheduleCreate(rule_id=missing, interval_seconds=120), req, "tenant-a")
    with refused(404, "Dream schedule not found"):
        await entity_dream.toggle_schedule(sid, missing, req, False, "tenant-a")


@pytest.mark.asyncio
async def test_score_rechecks_selected_policy_and_erasure(desk: Desk) -> None:
    configured = desk.client.patch(desk.base, headers=desk.headers, json={"effective_from": "2020-01-01"})
    assert configured.status_code == 200, configured.text
    req = request_for(desk.client, desk.tenant, key=desk.key)
    if desk.url:
        async with desk.state.store.sessions.begin() as session:
            with refused(409, "Policy changed during scoring"):
                await policy.confirm_route(session, desk.tenant, date(2026, 1, 1), uuid4())
            from jm_hosted.storage.entity_erasure import ensure_barrier_table
            await ensure_barrier_table(session)
            await session.execute(text("INSERT INTO entity_erasure_barriers (space_id, entity_id) "
                                       "VALUES (:s, :e)"), {"s": desk.sid, "e": desk.eid})
            with refused(410, "Space is fenced for erasure"):
                await policy.confirm_route(session, desk.tenant, date(2026, 1, 1), UUID(desk.sid))
    else:
        with refused(409, "Policy changed during scoring"):
            await score.issue_score(uuid4(), sample(), req, uuid4(), desk.tenant, as_of=date(2026, 1, 1))


def test_linked_snapshot_requires_live_peer_in_same_space() -> None:
    sid = uuid4()
    mapping = dict(fields={"related": [{"linked_entity": {"aggregate": "unique"}}]},
                   mappings=[{"entity_type": "person", "category": "routine", "factors": {"age": "related"}}])
    with refused(409, "Linked entity unavailable"):
        entity_snapshot.build_snapshot(tenant="t", space_id=sid, entity_id=uuid4(), category="routine", config=None,
                                       row={"entity_type": "person", "state": {}, "metadata": {}}, provided_factors=None,
                                       map_definition=mapping, peers={"related": [({}, None)]})


def test_regime_override_is_category_scoped(client: TestClient) -> None:
    sid = uuid4()
    req = request_for(client, "tenant-a")
    req.app.state.regime_closed = {("tenant-a", sid, "routine")}
    assert dashboard._forced_closed(req, "tenant-a", sid, "routine")
    assert not dashboard._forced_closed(req, "tenant-a", sid, "other")


@pytest.mark.asyncio
async def test_chain_target_reads_scoped_config_and_zdr_refuses_link(db_client: TestClient) -> None:
    tid, owner = tenant(db_client)
    sid = UUID(space(db_client, owner))
    req = request_for(db_client, tid)
    async with req.app.state.store.sessions() as session:
        target = await chains.config(req, session, tid, sid, target=True)
        assert target.name == "schedule"
    req.state.zdr = True
    with refused(403, "Persistent chaining is unavailable for this tenant"):
        await chains.create_chain(sid, Mock(), req, tid)


@pytest.mark.asyncio
async def test_propagation_routes_and_worker_refuse_missing_space(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted.propagation import router, worker
    from jm_hosted.storage.entity_dream import DreamLeaseLost
    tid, owner = tenant(db_client)
    missing = uuid4()
    store = request_for(db_client, tid).app.state.store
    async with store.sessions.begin() as session:
        with refused(404, "Unavailable space"):
            await router.install(session, tid, str(missing), "owner", Mock(), {})
        with pytest.raises(DreamLeaseLost, match="space admission fenced"):
            await worker.process(session, str(uuid4()), "stale", {})
    st = request_for(db_client, tid).app.state
    monkeypatch.setattr(st, "settings", st.settings.model_copy(update={"jm_v3_propagation": True}))
    path = f"/v1/spaces/{missing}/propagation-rules"
    for response in (db_client.get(path, headers=owner), db_client.delete(path + "/" + str(uuid4()), headers=owner)):
        assert response.status_code == 404 and response.json()["detail"] == "Unavailable space"


@pytest.mark.asyncio
async def test_worker_fences_deferred_claim_and_lost_slot(graph: Graph, monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy import delete
    from jm_hosted.propagation import worker
    from jm_hosted.propagation.schema_027 import work
    from jm_hosted.storage.entity_dream import DreamLeaseLost
    async with graph.sessions.begin() as session:
        await graph.seed(session, 5)
        assert await graph.final(session) == "queued"
        with monkeypatch.context() as m:
            m.setattr(worker, "admitted", AsyncMock(return_value=False))
            assert await worker.claim(session, "first") is None
        queued = (await session.execute(select(work))).mappings().one()
        assert queued["status"] == "queued" and queued["lease_token"] is None
        await session.execute(update(work).values(due_at=datetime.now(timezone.utc)))
        lease = await worker.claim(session, "second")
        assert lease
        await session.execute(delete(worker.slots))
        with pytest.raises(DreamLeaseLost, match="tenant lease lost"):
            await worker.process(session, *lease, {})
        assert await session.scalar(select(work.c.status)) == "running"


@pytest.mark.asyncio
async def test_conservation_declines_unconfigured_propagation(db_client: TestClient) -> None:
    from jm_hosted.propagation.schema_027 import work
    st = request_for(db_client, "t").app.state
    settings = st.settings.model_copy(update={"jm_v3_propagation": True, "jm_v3_propagation_fields": {}})
    async with st.store.sessions.begin() as session:
        await integration.final(session, settings, {"tenant_id": "t", "space_id": "s", "entity_id": "e"},
                                "observed", "CONFIRM", "allow")
        assert (await session.execute(select(work.c.id))).first() is None
    assert await integration.maintenance(st.store, settings, "idle", datetime.now(timezone.utc)) == 0


def test_duplicate_rule_options_do_not_override_owner_definition() -> None:
    from jm_hosted.propagation.rules import Rule
    with pytest.raises(ValueError, match="invalid or duplicate rule_config options"):
        Rule.model_validate({"delta": 1, "rule_config": {"delta": 2}})


@pytest.mark.asyncio
async def test_intake_rechecks_issuer_custody_and_erasure(pilot: Pilot, monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted.storage.expertise_intake import transaction
    d = pilot.d
    req = request_for(d.client, d.tenant, key=d.key)
    sid = UUID(d.sid)
    async def open_intake() -> None:
        async with transaction(req, d.tenant, sid) as tx:
            assert tx.space.id == sid
    if d.url:
        req.state.key_id = str(uuid4())
        with refused(403, "Active expertise authorization required"):
            await open_intake()
        req.state.key_id = d.key
        with monkeypatch.context() as m:
            m.setattr(d.state.store, "journal", None)
            with refused(503, "Expertise persistence is unavailable"):
                await open_intake()
        with monkeypatch.context() as m:
            m.setattr(d.state.store.journal, "requested", AsyncMock(return_value=True))
            with refused(410, "Erasure in progress"):
                await open_intake()
    else:
        with monkeypatch.context() as m:
            m.setattr(d.state, "entity_erasure_barriers", {(d.tenant, sid): d.eid}, raising=False)
            with refused(410, "Erasure in progress"):
                await open_intake()
    await open_intake()


@pytest.mark.asyncio
async def test_registry_scopes_lookup_binding_and_uncached_health(pilot: Pilot) -> None:
    from collections import OrderedDict
    from jm_hosted.routers.expertise_scan import resolve_adapter
    from jm_hosted.scoring.expertise_extraction import ScanInput
    from jm_hosted.storage.expertise_intake import transaction
    from jm_hosted.storage.extractor_registry import ExtractorRegistry, cached_health
    d = pilot.d
    req = request_for(d.client, d.tenant, key=d.key)
    async with transaction(req, d.tenant, UUID(d.sid)) as tx:
        reg = ExtractorRegistry(tx)
        with refused(404, "Extractor not found"):
            await reg.get("deterministic", "other")
        assert await reg.get("missing", d.tenant) is None
        built_in = await reg.get("deterministic", d.tenant)
        assert built_in
        cache: OrderedDict[Any, Any] = OrderedDict()
        assert (await cached_health(cache, built_in)).ok and not cache
        external = ScanInput.model_validate({**pilot.body(), "extractor": "missing"})
        with refused(403, "Extractor binding is not approved"):
            await resolve_adapter(tx, external, None)


@pytest.mark.parametrize("when", ["after_extract", "before_publish"])
def test_changed_calibration_aborts_preview(pilot: Pilot, monkeypatch: pytest.MonkeyPatch, when: str) -> None:
    from jm_hosted.routers import expertise_scan
    owner = expertise_scan.ValidationPipeline if when == "after_extract" else expertise_scan
    name = "extract" if when == "after_extract" else "prepare_preview"
    original = getattr(owner, name)
    async def recalibrate(*args: Any, **kwargs: Any) -> Any:
        result = await original(*args, **kwargs)
        pilot.bundle["version"] = "new-calibration"
        return result
    monkeypatch.setattr(owner, name, recalibrate)
    result = pilot.send(pilot.body())
    assert result.status_code == 409 and result.json()["detail"] == "Scan configuration changed"
    assert [r["status"] for r in pilot.stored()] == ["failed"]


def test_revoked_calibration_before_dispatch_prevents_external_charge(
    pilot: Pilot, registry: Registry, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from jm_hosted.routers import expertise_scan
    from jm_hosted.db.models import expertise_capacity
    from tests.test_replay_fix import rows
    reg = registry.register()
    registry.provision()
    pilot.bundle.update(extractor="remote", registration_id=reg["registration_id"], registration_revision=2,
                        provider_region="us", provider_retention_days=0)
    original = expertise_scan.prepare_preview
    async def before_extraction(*args: Any, **kwargs: Any) -> Any:
        pilot.bundle["version"] = "new-calibration"
        await args[-1].authorize_dispatch()
        return await original(*args, **kwargs)
    monkeypatch.setattr(expertise_scan, "prepare_preview", before_extraction)
    result = pilot.send({**pilot.body(), "extractor": "remote"})
    assert result.status_code == 409 and result.json()["detail"] == "Scan is no longer authorized"
    assert not rows(pilot.d, expertise_capacity)


@pytest.mark.asyncio
async def test_retry_after_entity_erasure_uses_persistent_journal(db_client: TestClient) -> None:
    from jm_hosted.storage.entity_erasure import erase_db
    tid, owner = tenant(db_client)
    sid, missing = space(db_client, owner), uuid4()
    store = request_for(db_client, tid).app.state.store
    journal = store.deletion_journal()
    await journal.request_entity(tid, sid, str(missing))
    assert await erase_db(store, tid, missing, replay=True) == {}
    assert await journal.entity_status_any(tid, str(missing))


@pytest.mark.asyncio
async def test_score_rechecks_tenant_actor_and_zdr_entity(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    tid, owner = tenant(db_client, zdr=True)
    req = request_for(db_client, tid)
    sid = UUID(space(db_client, owner))
    store = req.app.state.store
    with refused(404, "Tenant not found"):
        await flows.score(store, str(uuid4()), sid, sample(), uuid4(), req)
    with refused(403, "Persistent entities are unavailable for this tenant"):
        await flows.score(store, tid, sid, sample().model_copy(update={"entity_id": uuid4()}), uuid4(), req)
    monkeypatch.setattr(flows.partitions, "actor", AsyncMock(return_value={"status": "active"}))
    with refused(403, "Agent partitions unavailable for ZDR"):
        await flows.score(store, tid, sid, sample(), uuid4(), req)


@pytest.mark.asyncio
async def test_inflight_chain_change_cancels_score(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted.db.models import decisions
    from tests.ops_helpers import account
    tid, owner = account(db_client, "starter")
    sid = UUID(space(db_client, owner))
    req = request_for(db_client, tid)
    req.state.plan = "starter"
    monkeypatch.setattr(flows.decision_chaining, "db_inputs", AsyncMock(side_effect=[{"age": 0.2}, {"age": 0.8}]))
    with refused(409, "Chain snapshot changed during scoring"):
        await flows.score(req.app.state.store, tid, sid, sample(), uuid4(), req)
    async with req.app.state.store.sessions() as session:
        assert (await session.execute(select(decisions.c.receipt_id).filter_by(tenant_id=tid))).first() is None


@pytest.mark.asyncio
async def test_registration_consent_and_tenant_name_scope(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace
    from jm_hosted.billing.tiers import TIERS
    from jm_hosted.storage.expertise_intake import transaction
    from jm_hosted.storage.extractor_registry import ExtractorRegistry, Registration
    monkeypatch.setitem(TIERS, "free", replace(TIERS["free"], max_spaces=2))
    d = registry.d
    unauthorized = Registration.model_validate({**registry.cfg, "source_refs": [str(uuid4())]})
    request = request_for(d.client, d.tenant, key=d.key)
    async with transaction(request, d.tenant, UUID(d.sid)) as tx:
        bindings = ExtractorRegistry(tx)
        with refused(403, "External extraction consent required"):
            await bindings.register(d.tenant, unauthorized)
        assert await bindings.get(unauthorized.name, d.tenant) is None
    original = registry.register()
    sibling = d.client.post("/v1/spaces", headers=d.headers, json={"name": "sibling", "categories": ["claims"],
                            "actions": ["allow", "hold"], "factors": ["risk"], "oracle_policy": "fixture"})
    assert sibling.status_code == 201, sibling.text
    base = "/v1/spaces/" + sibling.json()["id"]
    policy_update = d.client.put(base + "/expertise/policy", headers=d.headers, json={
        "revision": 0, "enabled": True, "external_extraction": True, "source_refs": registry.cfg["source_refs"],
        "trusted_key_ids": [d.key]})
    assert policy_update.status_code == 200, policy_update.text
    collision = d.client.post(base + "/extractors", headers=d.headers, json=registry.cfg)
    assert collision.status_code == 409 and collision.json()["detail"] == "Extractor name unavailable"
    listed = d.client.get(registry.url, headers=d.headers).json()
    assert original["registration_id"] in [item.get("registration_id") for item in listed]


@pytest.mark.asyncio
async def test_pending_verify_rejects_absent_and_corrected_receipts(client: TestClient,
                                                                   headers: dict[str, str],
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.p3_helpers import score as issue
    req = request_for(client, "tenant-a")
    sid = UUID(space(client, headers))
    issued = issue(client, headers, str(sid))
    rid = UUID(issued["receipt_id"])
    payload = VerifyIn.model_validate({"receipt_id": str(uuid4()), "evidence_id": "review", "executed_action": issued["action"],
                                       "observed_at": datetime.now(timezone.utc)})
    with refused(404, "Receipt not found"):
        await verify.verify(sid, payload, req, "tenant-a", pending_review=True)
    reviewed = Mock(return_value={rid})
    monkeypatch.setattr(req.app.state.feedback_engine, "corrected_receipts", reviewed)
    with refused(409, "Correction already recorded for this receipt"):
        await verify.verify(sid, payload.model_copy(update={"receipt_id": rid}), req, "tenant-a", pending_review=True)
    reviewed.assert_called_once_with("tenant-a", sid)
    assert rid not in req.app.state.finals


def test_zdr_rejected_learning_preserves_observation_count(db_client: TestClient) -> None:
    import asyncio
    from sqlalchemy import func
    from jm_hosted.db.models import observations
    from tests.p3_helpers import score as issue
    from tests.test_zdr import _verify
    tid, owner = tenant(db_client, zdr=True)
    sid = space(db_client, owner)
    store = request_for(db_client, tid).app.state.store
    for i in range(20):
        rid = issue(db_client, owner, sid, 0.4)["receipt_id"]
        row = asyncio.run(store.decision(tid, rid))
        assert row["factors"] is None
        if i < 19:
            assert _verify(db_client, tid, owner, sid, rid, row["reference_id"]).is_success
    async def observation_count() -> int:
        async with store.sessions() as session:
            return int(await session.scalar(select(func.count()).select_from(observations).filter_by(receipt_id=rid)))
    denied = _verify(db_client, tid, owner, sid, rid, row["reference_id"], factors={"age": 0.7})
    assert denied.status_code == 409 and denied.json()["detail"] == "Factor commitment mismatch"
    assert asyncio.run(observation_count()) == 0
    accepted = _verify(db_client, tid, owner, sid, rid, row["reference_id"], factors={"age": 0.4})
    assert accepted.is_success and accepted.json()["learned"] and asyncio.run(observation_count()) == 1
