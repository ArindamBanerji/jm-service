"""Measured outcome retrieval, evidence provenance and retention regressions."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
import pytest
import sqlalchemy as sa

from jm_hosted.brain import JMBrain, records
from jm_hosted.main import create_app
from tests.ops_helpers import set_plan
from tests.p3_helpers import tenant
from tests.test_signed_evidence import _claims, _body


@dataclass
class Cases:
    client: TestClient
    tenant: str
    headers: dict[str, str]
    sid: str
    key: Ed25519PrivateKey
    prefix: str = "/v1"

    @property
    def url(self) -> str:
        return f"{self.prefix}/spaces/{self.sid}"

    def issue(self, value: float = .5, category: str = "routine") -> dict[str, Any]:
        r = self.client.post(self.url + "/score", headers={**self.headers, "Idempotency-Key": str(uuid4())},
            json={"reference": {"reference_id": "case_abc"}, "category": category, "factors": {"age": value}})
        assert r.status_code == 201, r.text
        return dict(r.json())

    def evidence(self, receipt: dict[str, Any], quality: float | None, *, pending: bool = False) -> dict[str, Any]:
        claims = _claims(self.tenant, self.sid, receipt, "case_abc", "inspection")
        if quality is not None:
            claims.update(outcome_schema="quality_v1", outcome_quality=float(quality))
        if pending:
            claims.update(state="pending", successful_action=None)
        body = _body(self.key, claims)
        if quality is not None:
            body["outcome_quality"] = quality
        return body

    def verify(self, body: dict[str, Any]) -> dict[str, Any]:
        r = self.client.post(self.url + "/verify", headers=self.headers, json=body)
        assert r.status_code == 200, r.text
        return dict(r.json())

    def predict(self, value: float = .5, category: str = "routine", op: str = "predict") -> dict[str, Any]:
        r = self.client.post(self.url + "/" + op, headers=self.headers,
            json={"category": category, "factors": {"age": value}, "proposed_action": "do"})
        assert r.status_code == 200, r.text
        return dict(r.json())

    def metrics(self) -> dict[str, Any]:
        r = self.client.get(self.url + "/brain", headers=self.headers)
        assert r.status_code == 200, r.text
        return dict(r.json())


def create(client: TestClient, monkeypatch: pytest.MonkeyPatch, *, durable: bool = False, zdr: bool = False,
           k: int = 1, enabled: bool = True, prefix: str = "/v1") -> Cases:
    tid, headers = tenant(client, zdr) if durable else ("tenant-a", {"X-API-Key": "demo-owner-a"})
    key = Ed25519PrivateKey.generate()
    monkeypatch.setenv("JM_EVIDENCE_PUBLIC_KEYS", json.dumps({tid: {"inspection": {
        "v1": key.public_key().public_bytes_raw().hex()}}}))
    config: dict[str, Any] = {"name": "inspections", "categories": ["routine", "urgent"], "actions": ["do", "wait"],
                              "factors": ["age"], "oracle_policy": "inspection"}
    if enabled:
        config["brain"] = {"enabled": True, "k": k}
    r = client.post(prefix + "/spaces", headers=headers, json=config)
    assert r.status_code == 201, r.text
    return Cases(client, tid, headers, r.json()["id"], key, prefix)


@pytest.fixture
def cases(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Cases:
    return create(client, monkeypatch)


@pytest.fixture
def db(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Cases:
    return create(db_client, monkeypatch, durable=True)


def sample(i: int, value: float = .5, quality: float = .8, action: str = "do") -> dict[str, Any]:
    return dict(tenant_id="a", space_id="s", receipt_id=str(UUID(int=i)), category="routine",
                factors={"age": value}, outcome_quality=quality, executed_action=action, epoch=0, partition=None)


async def fill(brain: JMBrain, *rows: dict[str, Any]) -> None:
    for row in rows:
        await brain.on_decision_verified(**row)


def query(**extra: Any) -> dict[str, Any]:
    return dict({"tenant_id": "a", "space_id": "s", "category": "routine",
                 "factors": {"age": .5}, "proposed_action": "do"}, **extra)


@pytest.mark.asyncio
async def test_neighbor_mean_correct() -> None:
    b = JMBrain(3)
    await fill(b, *(sample(i, i / 10, i / 10) for i in range(10)))
    p = await b.predict_outcome(**query())
    assert p.neighbor_count == 3 and p.predicted_quality == pytest.approx(.5)


@pytest.mark.asyncio
async def test_action_encoding_one_hot() -> None:
    b = JMBrain(1)
    await fill(b, sample(1, .5, 0, "wait"), sample(2, 1, 1))
    assert (await b.predict_outcome(**query())).predicted_quality == 1


@pytest.mark.asyncio
async def test_tie_order_by_receipt_id() -> None:
    b = JMBrain(1)
    await fill(b, sample(9, quality=0), sample(2, quality=1))
    assert (await b.predict_outcome(**query())).predicted_quality == 1


@pytest.mark.asyncio
async def test_inverse_variance_confidence() -> None:
    b = JMBrain(2)
    await fill(b, sample(1, quality=0), sample(2, quality=1))
    p = await b.predict_outcome(**query())
    assert p.variance == .25 and p.confidence == pytest.approx(1 / .26)


@pytest.mark.asyncio
async def test_threshold_equality_not_risky() -> None:
    b = JMBrain(1)
    await fill(b, sample(1, quality=.5))
    assert (await b.flag_risky(**query())).is_risky is False


@pytest.mark.asyncio
@pytest.mark.parametrize("k,n,ready", [(10, 9, False), (10, 10, True), (100, 50, False), (100, 100, True)])
async def test_readiness(k: int, n: int, ready: bool) -> None:
    b = JMBrain(k)
    await fill(b, *(sample(i) for i in range(n)))
    p = await b.predict_outcome(**query())
    assert p.eligible_count == n and p.k == k and (p.status == "ok") == ready
    assert p.neighbor_count == (k if ready else 0)


@pytest.mark.asyncio
async def test_metrics_categories_correct() -> None:
    b = JMBrain(2)
    await fill(b, sample(1), {**sample(2), "category": "urgent"})
    m = await b.get_metrics(tenant_id="a", space_id="s")
    assert m.categories == ["routine", "urgent"] and m.eligible_count == 2 and m.is_ready
    assert not (await b.get_metrics(tenant_id="a", space_id="s", category="urgent")).is_ready
    assert m.oldest_record_at and m.newest_record_at and m.oldest_record_at <= m.newest_record_at


@pytest.mark.asyncio
async def test_constant_quality_other_action_and_boundary_factors() -> None:
    b = JMBrain(10)
    await fill(b, *(sample(i, value=float(i % 2)) for i in range(20)))
    p = await b.predict_outcome(**query(factors={"age": 1.0}, proposed_action="wait"))
    assert (p.predicted_quality, p.variance, p.confidence) == (.8, 0., 100.)


def test_verified_decision_creates_brain_record(db: Cases) -> None:
    result = db.verify(db.evidence(db.issue(), .25))
    assert not result["learned"] and db.predict()["predicted_quality"] == .25


def test_absent_quality_no_record(db: Cases) -> None:
    db.verify(db.evidence(db.issue(), None))
    assert db.metrics()["eligible_count"] == 0


def test_replay_conflict_idempotent(db: Cases) -> None:
    receipt = db.issue()
    body = db.evidence(receipt, .7)
    assert db.verify(body) == db.verify(body)
    assert db.client.post(db.url + "/verify", headers=db.headers, json=db.evidence(receipt, .3)).status_code == 409
    assert db.metrics()["eligible_count"] == 1


def test_no_label_no_record(cases: Cases) -> None:
    receipt = cases.issue()
    assert cases.verify(cases.evidence(receipt, .2, pending=True))["verdict"] == "NO_LABEL"
    assert cases.metrics()["eligible_count"] == 0
    cases.verify(cases.evidence(receipt, .7))
    assert cases.metrics()["eligible_count"] == 1


def test_unsigned_quality_rejected(cases: Cases) -> None:
    body = cases.evidence(cases.issue(), .3)
    del body["signed_evidence"]
    assert cases.client.post(cases.url + "/verify", headers=cases.headers, json=body).status_code == 422
    assert cases.metrics()["eligible_count"] == 0


def test_altered_quality_rejected(cases: Cases) -> None:
    body = cases.evidence(cases.issue(), .7)
    body["outcome_quality"] = .3
    assert cases.client.post(cases.url + "/verify", headers=cases.headers, json=body).status_code == 422
    assert cases.metrics()["eligible_count"] == 0


def test_rollback_no_record(db: Cases, migrated_url: str) -> None:
    # A failure downstream of observation and brain insertion must roll back both.
    receipt = db.issue()
    engine = sa.create_engine(migrated_url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TRIGGER reject_brain AFTER INSERT ON jm_brain_records "
                                 "BEGIN SELECT RAISE(ABORT, 'verification failed'); END")
        body = db.evidence(receipt, .3)
        from sqlalchemy.exc import IntegrityError
        with pytest.raises(IntegrityError, match="verification failed"):
            db.client.post(db.url + "/verify", headers=db.headers, json=body)
        assert db.metrics()["eligible_count"] == 0
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP TRIGGER reject_brain")
        db.verify(body)
        assert db.metrics()["eligible_count"] == 1
    finally:
        engine.dispose()


def test_restart_safe(db: Cases) -> None:
    body = db.evidence(db.issue(), .4)
    db.verify(body)
    with TestClient(create_app()) as restarted:
        assert restarted.post(db.url + "/verify", headers=db.headers, json=body).status_code == 200
        assert restarted.get(db.url + "/brain", headers=db.headers).json()["eligible_count"] == 1


def test_tenant_isolation(db: Cases) -> None:
    db.verify(db.evidence(db.issue(), .4))
    _, other = tenant(db.client)
    assert db.client.get(db.url + "/brain", headers=other).status_code == 404


@pytest.mark.asyncio
async def test_partition_epoch_isolation() -> None:
    b = JMBrain(1, epoch=3, partition="p")
    row = {**sample(1), "epoch": 3, "partition": "p"}
    await fill(b, row, {**row, "epoch": 2, "receipt_id": "old"}, {**row, "partition": "q", "receipt_id": "other"})
    for epoch, partition, n in [(3, "p", 1), (2, "p", 0), (3, "q", 0), (3, None, 0)]:
        view = JMBrain(1, memory=b.memory, epoch=epoch, partition=partition)
        assert (await view.predict_outcome(**query())).eligible_count == n


def test_zdr_no_record(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    b = create(db_client, monkeypatch, durable=True, zdr=True)
    b.verify(b.evidence(b.issue(), .9))
    assert b.metrics()["eligible_count"] == 0


def test_disabled_config_no_records(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    b = create(client, monkeypatch, enabled=False)
    b.verify(b.evidence(b.issue(), .9))
    assert not getattr(client.app, "state").brain_records


def test_legacy_space_unaffected(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    b = create(client, monkeypatch, enabled=False)
    body = b.evidence(b.issue(), None)
    del body["signed_evidence"]
    assert b.verify(body)["evidence_source"] == "reported"
    assert b.verify(body)["verdict"] == "CONFIRM"


def test_predict_insufficient(cases: Cases) -> None:
    assert cases.predict() == {"status": "insufficient_records", "predicted_quality": None,
        "confidence": None, "neighbor_count": 0, "eligible_count": 0, "k": 1, "variance": None}
    assert cases.predict(op="warn")["is_risky"] is None


@pytest.mark.parametrize("quality,risky", [(.1, True), (.9, False)])
def test_warn(cases: Cases, quality: float, risky: bool) -> None:
    cases.verify(cases.evidence(cases.issue(), quality))
    result = cases.predict(op="warn")
    assert result["is_risky"] is risky and result["status"] == ("risky" if risky else "ok")


def test_predict_disabled_403(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    b = create(client, monkeypatch, enabled=False)
    for method, path in [("POST", "/predict"), ("POST", "/warn"), ("GET", "/brain")]:
        args: dict[str, Any] = {"json": {"proposed_action": "do", "category": "routine", "factors": {"age": 0}}} if method == "POST" else {}
        assert client.request(method, b.url + path, headers=b.headers, **args).status_code == 403


def test_predict_wrong_space_404(cases: Cases) -> None:
    r = cases.client.post(f"/v1/spaces/{uuid4()}/predict", headers=cases.headers,
        json={"proposed_action": "do", "category": "routine", "factors": {"age": 1}})
    assert r.status_code == 404


def test_invalid_query_422(cases: Cases) -> None:
    changes: list[dict[str, Any]] = [{"factors": {}}, {"factors": {"age": .5, "extra": 1}}, {"factors": {"age": float("inf")}},
               {"proposed_action": "unknown"}, {"category": "unknown"}]
    for change in changes:
        body = {"proposed_action": "do", "category": "routine", "factors": {"age": 1}, **change}
        r = cases.client.post(cases.url + "/predict", headers={**cases.headers, "Content-Type": "application/json"},
                              content=json.dumps(body))
        assert r.status_code == 422, change


def test_enabled_space_requires_measurement_source(client: TestClient, headers: dict[str, str],
                                                   sample_space_config: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JM_EVIDENCE_PUBLIC_KEYS", raising=False)
    r = client.post("/v1/spaces", headers=headers, json={**sample_space_config, "brain": {"enabled": True}})
    assert r.status_code == 422 and "measurement source" in r.json()["detail"]


def test_durable_epoch_and_agent_visibility(db: Cases, migrated_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted.conservation.partitions import credentials, registry
    from jm_hosted.db.models import entity_epochs, entity_maps
    engine = sa.create_engine(migrated_url)
    stale = db.issue()
    db.verify(db.evidence(db.issue(), .9))
    assert db.metrics()["eligible_count"] == 1
    agent = str(uuid4())
    key = db.client.post(f"/v1/tenants/{db.tenant}/keys", headers=db.headers, json={"role": "scorer"})
    assert key.status_code == 201, key.text
    agent_headers = {"Authorization": "Bearer " + key.json()["api_key"]}
    state = getattr(db.client.app, "state")
    monkeypatch.setattr(state, "settings", state.settings.model_copy(update={"jm_v3_agents": True}))
    try:
        with engine.begin() as conn:
            conn.execute(entity_epochs.insert().values(id=str(uuid4()), tenant_id=db.tenant, space_id=db.sid,
                epoch=1, state="active", geometry_hash="0"*64, categories=["routine","urgent"],
                actions=["do","wait"], factors=["age"], prior=[.5]*4, expressions={}))
            conn.execute(entity_maps.insert().values(space_id=db.sid, revision=1, definition={}))
            conn.execute(sa.insert(registry).values(agent_id=agent, space_id=db.sid, tenant_id=db.tenant,
                name="inspector", allowed_entity_types=["raw"], allowed_categories=["routine"], read_fields=["age"]))
            conn.execute(sa.insert(credentials).values(agent_id=agent, space_id=db.sid, tenant_id=db.tenant,
                key_id=key.json()["key_id"], role="scorer", can_verify=False))
        db.verify(db.evidence(stale, .6))
        assert db.metrics()["eligible_count"] == 0
        scoped = db.client.post(db.url + "/score", headers={**agent_headers, "Idempotency-Key": str(uuid4())},
            json={"category": "routine", "reference": {"reference_id": "case_abc"}, "agent_id": agent,
                  "factors": {"age": .5}})
        assert scoped.status_code == 201, scoped.text
        db.verify(db.evidence(scoped.json(), .4))
        assert db.metrics()["eligible_count"] == 0
        body = {"category": "routine", "factors": {"age": .5}, "proposed_action": "do"}
        reply = db.client.post(db.url + "/predict", headers=agent_headers, json=body)
        assert reply.status_code == 200 and reply.json()["predicted_quality"] == .4, reply.text
        assert db.client.get(db.url + "/brain", headers=agent_headers).json()["categories"] == ["routine"]
        assert db.client.get(db.url + "/brain?category=urgent", headers=agent_headers).status_code == 403
    finally:
        engine.dispose()


def test_no_auth_401(cases: Cases) -> None:
    r = cases.client.post(cases.url + "/predict",
        json={"proposed_action": "do", "category": "routine", "factors": {"age": 1}})
    assert r.status_code == 401


def test_combined_app_flow(monkeypatch: pytest.MonkeyPatch, api_environment: None) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    import combined_app
    monkeypatch.setattr(combined_app.app, "state", create_app(in_memory=True).state)
    client = TestClient(combined_app.app, headers={"X-API-Key": "demo-owner-a"})
    try:
        b = create(client, monkeypatch, prefix="/jm/v1")
        b.verify(b.evidence(b.issue(), .7))
        assert b.predict()["predicted_quality"] == .7
        assert b.predict(op="warn")["is_risky"] is False
        assert b.metrics()["eligible_count"] == 1
    finally:
        client.close()


def test_migration_upgrade(migrated_url: str) -> None:
    engine = sa.create_engine(migrated_url)
    try:
        assert sa.inspect(engine).has_table("jm_brain_records")
        assert sa.inspect(engine).get_indexes("jm_brain_records")[0]["name"] == "ix_brain_scope"
    finally:
        engine.dispose()


def test_migration_downgrade(migrated_url: str) -> None:
    eng = sa.create_engine(migrated_url)
    try:
        command.downgrade(Config("alembic.ini"), "035_entity_erasure_barriers")
        assert not sa.inspect(eng).has_table("jm_brain_records")
    finally:
        eng.dispose()


def test_migration_roundtrip(db: Cases, migrated_url: str) -> None:
    db.verify(db.evidence(db.issue(), .3))
    assert db.metrics()["eligible_count"] == 1
    cfg = Config("alembic.ini")
    command.downgrade(cfg, "035_entity_erasure_barriers")
    command.upgrade(cfg, "head")
    assert db.metrics()["eligible_count"] == 0


def test_full_lifecycle(cases: Cases) -> None:
    for i in range(20):
        cases.verify(cases.evidence(cases.issue(i / 20), i / 20))
    assert cases.predict()["predicted_quality"] == .5
    assert cases.predict(op="warn")["is_risky"] is False
    assert cases.metrics()["eligible_count"] == 20


def test_accumulation_improves(cases: Cases) -> None:
    cases.verify(cases.evidence(cases.issue(0), 0))
    initial_error = abs(cases.predict(.99)["predicted_quality"] - .99)
    for i in range(1, 50):
        cases.verify(cases.evidence(cases.issue(i / 50), i / 50))
    assert abs(cases.predict(.99)["predicted_quality"] - .99) < initial_error


def test_cross_category_isolation(cases: Cases) -> None:
    cases.verify(cases.evidence(cases.issue(category="urgent"), .6))
    assert cases.predict()["eligible_count"] == 0
    assert cases.metrics()["categories"] == ["urgent"]


def test_concurrent_score_verify_predict(cases: Cases) -> None:
    set_plan(cases.client, cases.tenant, "starter")

    def work(i: int) -> None:
        cases.verify(cases.evidence(cases.issue(i / 10), i / 10))
        assert cases.predict()["status"] == "ok"
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(work, range(8)))
    assert cases.metrics()["eligible_count"] == 8


def test_purge_then_predict(db: Cases, migrated_url: str) -> None:
    from jm_hosted import purge
    db.verify(db.evidence(db.issue(), .5))
    assert db.metrics()["eligible_count"] == 1
    assert purge.main(["init-journal"]) == 0
    assert purge.main(["request", db.tenant]) == 0
    engine = sa.create_engine(migrated_url)
    try:
        with engine.connect() as conn:
            assert conn.scalar(sa.select(sa.func.count()).select_from(records)) == 0
    finally:
        engine.dispose()
    assert db.client.get(db.url + "/brain", headers=db.headers).status_code in (401, 410)
