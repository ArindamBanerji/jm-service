"""Exercise the public chain contract in memory and on a migrated SQL database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, func

from jm_hosted.db.models import billing_accounts, spaces
from jm_hosted.models import SpaceCreate
from tests.test_signed_evidence import _body, _claims
from jm_hosted.storage import decision_chaining
from tests.ops_helpers import account
from tests.p3_helpers import tenant


pytestmark = pytest.mark.usefixtures("paid_memory_tenants")


class Workflow:
    def __init__(self, client, headers, owner='tenant-a', db_url=None):
        self.client = client
        self.owner, self.db_url = owner, db_url
        self.next_period = date(2026, 1, 1)
        self.headers = headers
        self.a = self.space("Buyer", "pack")
        self.b = self.space("AP", "invoice")
        self.c = self.space("Treasury", "due")

    def call(self, verb, path, body=None):
        return self.client.request(verb, "/v1/spaces" + path, json=body,
            headers={**self.headers, "Idempotency-Key": str(uuid4())})

    def space(self, name, factor):
        # When running beside date-based policy routing, give explicit spaces
        # distinct policy windows. Chaining always addresses spaces by ID.
        dates = {}
        if "effective_from" in SpaceCreate.model_fields:
            dates["effective_from"] = self.next_period.isoformat()
            self.next_period += timedelta(days=1)
            dates["effective_until"] = self.next_period.isoformat()
        r = self.call("POST", "", {**dates, "name": name, "categories": ["routine"], "actions": ["accept", "review"],
                                   "factors": [factor], "oracle_policy": "fixture"})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def chain(self, source=None, target=None, mapping=None, **extra):
        return self.call("POST", f"/{source or self.a}/chain", {
            "target_space_id": target or self.b, "factor_mapping": {"pack": "invoice"} if mapping is None else mapping, **extra})

    def monitor(self, space=None):
        r = self.call("GET", f"/{space or self.a}/chain")
        assert r.is_success, r.text
        return r.json()["chains"]

    def events(self, space=None, limit=20):
        r = self.call("GET", f"/{space or self.a}/chain/history?limit={limit}")
        assert r.is_success, r.text
        return r.json()["events"]

    def score(self, space=None, value=.85, ref="invoice-case"):
        sp = space or self.a
        factor = {self.a: "pack", self.b: "invoice", self.c: "due"}[sp]
        r = self.call("POST", f"/{sp}/score", {"category": "routine", "reference": {"reference_id": ref},
                                               "factors": {factor: value}})
        assert r.status_code == 201, r.text
        return r.json()

    def evidence(self, score, override=False):
        return {"receipt_id": score["receipt_id"], "executed_action":
                ("review" if score["action"] == "accept" else "accept") if override else score["action"],
                "observed_at": datetime.now(timezone.utc).isoformat(), "evidence_id": "outcome"}

    def verify(self, space, payload):
        r = self.call("POST", f"/{space}/verify", payload)
        assert r.status_code == 200, r.text
        return r.json()

    def cycle(self, space=None, **kwargs):
        sp = space or self.a
        return self.verify(sp, self.evidence(self.score(sp, **kwargs)))

    def warm(self, space=None):
        for _ in range(19):
            self.cycle(space, ref="qualification")


@pytest.fixture(params=["memory", "database"])
def flow(request, monkeypatch):
    if request.param == "memory":
        monkeypatch.setattr("jm_hosted.routers.spaces.enforce_space_limit", lambda *_: None)
        return Workflow(request.getfixturevalue("client"), request.getfixturevalue("headers"))
    client = request.getfixturevalue("db_client")
    owner, headers = tenant(client)
    engine = create_engine(request.getfixturevalue("migrated_url"))
    with engine.begin() as conn:
        conn.execute(billing_accounts.update().where(billing_accounts.c.tenant_id == owner)
                     .values(pending_plan="pro", effective_at=func.now()))
    engine.dispose()
    return Workflow(client, headers, owner, request.getfixturevalue('migrated_url'))


def test_monitor_lifecycle(flow):
    assert flow.monitor() == [] and flow.events() == []
    c = flow.chain()
    assert c.status_code == 201, c.text
    row, = flow.monitor()
    assert row["chain_id"] == c.json()["chain_id"] and row["propagation_count"] == 0
    assert row["target_name"] == "AP" and row["last_propagated_at"] is None
    assert flow.chain(target=flow.c, mapping={"confirmed": "due"}).status_code == 201
    assert len(flow.monitor()) == 2
    path = f'/{flow.a}/chain/{row["chain_id"]}'
    assert flow.call("DELETE", path).status_code == 204
    assert flow.call("DELETE", path).status_code == 404
    assert len(flow.monitor()) == 1


@pytest.mark.parametrize("mapping", [{}, {"absent": "invoice"}, {"pack": "absent"},
                                     {"pack": "invoice", "confirmed": "invoice"}])
def test_invalid_mapping(flow, mapping):
    assert flow.chain(mapping=mapping).status_code == 422


@pytest.mark.parametrize("extra", [{"propagation_mode": "on_score"}, {"surprise": 1}])
def test_invalid_options(flow, extra):
    assert flow.chain(**extra).status_code == 422


def test_missing_spaces(flow):
    assert flow.chain(target=str(uuid4())).status_code == 404
    assert flow.chain(source=str(uuid4())).status_code == 404


def test_tenant_boundary(flow):
    if flow.client.app.state.store is None:
        other = {"X-API-Key": "demo-owner-b"}
    else:
        _, other = account(flow.client, "pro")
    r = flow.client.post("/v1/spaces", headers=other, json={"name": "Foreign", "categories": ["routine"],
        "actions": ["accept", "review"], "factors": ["invoice"], "oracle_policy": "fixture"})
    assert r.status_code == 201, r.text
    assert flow.chain(target=r.json()["id"]).status_code == 403
    assert flow.client.get(f"/v1/spaces/{flow.a}/chain/history", headers=other).status_code == 404


def test_duplicate_and_self(flow):
    assert flow.chain().status_code == 201
    assert flow.chain().status_code == 409
    assert flow.chain(target=flow.a, mapping={"pack": "pack"}).status_code == 422


@pytest.mark.parametrize("long", [False, True])
def test_cycles(flow, long):
    assert flow.chain().status_code == 201
    if long:
        assert flow.chain(flow.b, flow.c, {"invoice": "due"}).status_code == 201
    sp, field = (flow.c, "due") if long else (flow.b, "invoice")
    assert flow.chain(sp, flow.a, {field: "pack"}).status_code == 422


def test_concurrent_opposite_edges(flow):
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(flow.chain)
        b = pool.submit(flow.chain, flow.b, flow.a, {"invoice": "pack"})
        assert sorted([a.result().status_code, b.result().status_code]) == [201, 422]


def test_history_limits(flow):
    for limit in (0, 201):
        assert flow.call("GET", f"/{flow.a}/chain/history?limit={limit}").status_code == 422


def test_closed_gate(flow):
    flow.chain()
    result = flow.cycle()
    assert result["gate"]["status"] == "CLOSED" and not result["learned"]
    assert result["propagated_to"] == [] and flow.events() == []


def test_three_stages_and_retained_history(flow):
    flow.warm()
    flow.warm(flow.b)
    ab = flow.chain().json()["chain_id"]
    assert flow.chain(flow.b, flow.c, {"invoice": "due"}).status_code == 201
    assert flow.score(flow.c, .1)["propagated_factors"] == {}
    result = flow.cycle(value=.82)
    assert result["learned"] and result["propagated_to"] == ["AP"]
    assert flow.events(flow.b) == [] and flow.score(flow.c)["propagated_factors"] == {}
    if hasattr(flow.client, "app"):
        app = flow.client.app
        app.state.entity_feature_tenants = getattr(app.state, "entity_feature_tenants", set()) | {flow.owner}
        entity_id = decision_chaining.snapshot_id(UUID(flow.b), "invoice-case")
        entity_url = f"/v1/entities/{entity_id}"
        state = flow.client.get(entity_url, headers=flow.headers).json()["state"]
        binding = flow.client.get(entity_url + "/config", params={"space_id": flow.b}, headers=flow.headers).json()
        assert {name: state[field] for field, name in binding["factor_map"].items()} == {"invoice": .82}
    assert flow.score(flow.b, ref="another-case")["propagated_factors"] == {}
    invoice = flow.score(flow.b, .1)
    assert invoice["propagated_factors"] == {"invoice": .82}
    assert flow.verify(flow.b, flow.evidence(invoice))["propagated_to"] == ["Treasury"]
    assert flow.score(flow.c, .1)["propagated_factors"] == {"due": .82}
    assert flow.events(flow.b)[0]["factors_written"] == {"due": .82}
    assert flow.call("DELETE", f"/{flow.a}/chain/{ab}").status_code == 204
    assert flow.cycle(value=.3)["propagated_to"] == []
    assert flow.score(flow.b)["propagated_factors"] == {"invoice": .82}
    assert flow.events()[0]["chain_id"] == ab
    new = flow.chain().json()["chain_id"]
    assert new != ab and flow.monitor()[0]["propagation_count"] == 0


def test_fanout_failure_isolation(flow, monkeypatch):
    flow.warm()
    d = flow.space("Audit", "flag")
    assert flow.chain().status_code == 201
    assert flow.chain(target=flow.c, mapping={"confirmed": "due"}).status_code == 201
    assert flow.chain(target=d, mapping={"confirmed": "flag"}).status_code == 201
    assert set(flow.cycle()["propagated_to"]) == {"AP", "Treasury", "Audit"}
    original = decision_chaining.write_snapshot

    async def fail_one(request, session, tenant, target, reference, receipt, values):
        if str(target) == flow.b:
            raise RuntimeError("unavailable")
        await original(request, session, tenant, target, reference, receipt, values)

    monkeypatch.setattr(decision_chaining, "write_snapshot", fail_one)
    result = flow.cycle()
    assert result["learned"] and set(result["propagated_to"]) == {"Treasury", "Audit"}
    assert result["propagation_errors"] == ["AP: Target snapshot write failed"]
    logs = flow.events()
    assert len(logs) == 6 and sum(e["status"] == "failed" for e in logs) == 1
    assert len(flow.events(limit=2)) == 2
    assert all(row["last_propagated_at"] for row in flow.monitor())


def test_sparse_outcome_failure(flow):
    flow.warm()
    flow.chain(mapping={"outcome_quality": "invoice"})
    result = flow.cycle()
    assert result["learned"] and result["propagation_errors"] == ["AP: Mapped outcome field unavailable"]
    assert flow.events()[0]["factors_written"] == {}
    assert flow.monitor()[0]["propagation_count"] == 0


def test_concurrent_verify_once(flow):
    flow.warm()
    flow.chain()
    payload = flow.evidence(flow.score())
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: flow.verify(flow.a, payload), range(2)))
    assert responses[0] == responses[1]
    assert responses[0]["propagated_to"] == ["AP"]
    assert len(flow.events()) == 1
    assert flow.monitor()[0]["propagation_count"] == 1


def test_space_deletion_cascades_both_directions(flow):
    flow.warm()
    ab = flow.chain().json()["chain_id"]
    flow.chain(flow.b, flow.c, {"invoice": "due"})
    flow.cycle()
    assert flow.call("DELETE", f"/{flow.b}").status_code == 204
    assert flow.monitor() == []
    assert flow.events()[0]["chain_id"] == ab
    assert flow.cycle()["propagated_to"] == []


def test_target_independent_and_zero_survives(flow):
    flow.warm()
    flow.chain(mapping={"confirmed": "invoice"})
    s = flow.score()
    r = flow.verify(flow.a, flow.evidence(s, override=True))
    assert r["verdict"] == "OVERRIDE" and r["propagated_to"] == ["AP"]
    b = flow.score(flow.b)
    assert b["propagated_factors"] == {"invoice": 0}
    assert flow.verify(flow.b, flow.evidence(b))["gate"]["status"] == "CLOSED"


def test_verified_correction_handed_to_ap(flow):
    flow.warm()
    issued = flow.score()
    evidence = flow.evidence(issued, override=True)
    approved = evidence["executed_action"]
    assert approved != issued["action"]
    assert flow.chain(mapping={"action:" + approved: "invoice"}).status_code == 201
    result = flow.verify(flow.a, evidence)
    assert result["verdict"] == "OVERRIDE" and result["resolved_action"] == approved
    assert flow.score(flow.b)["propagated_factors"] == {"invoice": 1}


def test_signed_quality_handoff(flow, monkeypatch):
    flow.warm()
    key = Ed25519PrivateKey.generate()
    monkeypatch.setenv("JM_EVIDENCE_PUBLIC_KEYS", json.dumps({
        flow.owner: {"fixture": {"v1": key.public_key().public_bytes_raw().hex()}}}))
    flow.chain(mapping={"outcome_quality": "invoice"})
    receipt = flow.score()
    claims = _claims(flow.owner, flow.a, receipt, "invoice-case", "fixture")
    claims.update(outcome_quality=.74, outcome_schema="quality_v1")
    result = flow.verify(flow.a, {**_body(key, claims), "outcome_quality": .74})
    assert result["evidence_source"] == "attested" and result["propagated_to"] == ["AP"]
    assert flow.score(flow.b)["propagated_factors"] == {"invoice": .74}


def test_chain_survives_target_config_update(flow):
    chain = flow.chain().json()
    if flow.db_url is None:
        flow.client.app.state.spaces[flow.owner, UUID(flow.b)].config.name = "Payables"
    else:
        engine = create_engine(flow.db_url)
        with engine.begin() as conn:
            config = conn.execute(spaces.select().where(spaces.c.id == flow.b)).mappings().one()["config"]
            conn.execute(spaces.update().where(spaces.c.id == flow.b).values(name="Payables", config={**config, "name": "Payables"}))
        engine.dispose()
    current, = flow.monitor()
    assert current["chain_id"] == chain["chain_id"] and current["target_name"] == "Payables"
    flow.warm()
    assert flow.cycle()["propagated_to"] == ["Payables"]


def test_combined_app_mounts_all_operations(client, headers, monkeypatch):
    from contextlib import closing
    from pathlib import Path
    from fastapi.testclient import TestClient

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    import combined_app
    monkeypatch.setattr("jm_hosted.routers.spaces.enforce_space_limit", lambda *_: None)
    monkeypatch.setattr(combined_app.app, "state", client.app.state)
    flow = Workflow(client, headers)
    # The fixture already owns JM's lifespan. Exercise the combined router
    # without starting its separate DLJ deployment.
    with closing(TestClient(combined_app.app, headers=headers)) as combined:
        url = f"/jm/v1/spaces/{flow.a}/chain"
        r = combined.post(url, json={"target_space_id": flow.b, "factor_mapping": {"confirmed": "invoice"}})
        assert r.status_code == 201, r.text
        chain_id = r.json()["chain_id"]
        assert combined.get(url).json()["chains"][0]["chain_id"] == chain_id
        assert combined.get(url + "/history").json()["events"] == []
        assert combined.delete(url + "/" + chain_id).status_code == 204


def test_sql_write_rolls_back_only_the_target(db_client, migrated_url):
    owner, headers = tenant(db_client)
    engine = create_engine(migrated_url)
    try:
        with engine.begin() as conn:
            conn.execute(billing_accounts.update().where(billing_accounts.c.tenant_id == owner)
                .values(pending_plan="pro", effective_at=func.now()))
            conn.exec_driver_sql("""CREATE TRIGGER reject_chain_success BEFORE INSERT ON chain_propagation_log
                WHEN NEW.status='success' BEGIN SELECT RAISE(ABORT, 'injected target failure'); END""")
        flow = Workflow(db_client, headers, owner, migrated_url)
        flow.warm()
        flow.chain()
        result = flow.cycle()
        assert result["learned"] and result["propagation_errors"] == ["AP: Target snapshot write failed"]
        assert flow.score(flow.b)["propagated_factors"] == {}
        assert flow.events()[0]["status"] == "failed"
        assert flow.monitor()[0]["propagation_count"] == 0
    finally:
        engine.dispose()
