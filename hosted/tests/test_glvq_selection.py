"""Exercise scorer selection against the hosted API, native GAE and durable checkpoints."""
from datetime import datetime, timezone
from uuid import UUID, uuid4
from typing import Any

import numpy as np
import pytest
from gae import GLVQScorer
from sqlalchemy import create_engine, select

from jm_hosted.db.models import audit_operations, spaces
from jm_hosted.models import SpaceCreate
from jm_hosted.scoring.checkpoint import capture, mac, restore
from jm_hosted.scoring.scorer_wrapper import build_scorer, score_factors, tensor
from tests.p3_helpers import isolated_app, tenant
from tests.test_security import security_db  # noqa: F401


CONFIG: dict[str, Any] = dict(name="Claims", oracle_policy="fixture", categories=["auto", "home"],
              actions=["approve", "review"], factors=["severity", "urgency"])


class Desk:
    def __init__(self, client, headers):
        self.client, self.headers = client, headers
        self.sid = ""

    def call(self, method, path, body=None, status=200):
        response = self.client.request(method, "/v1/spaces" + path, json=body,
            headers={**self.headers, "Idempotency-Key": str(uuid4())})
        assert response.status_code == status, response.text
        return response.json()

    def create(self, **config):
        space = self.call("POST", "", {**CONFIG, **config}, 201)
        self.sid = "/" + space["id"]
        return space["config"]

    def score(self, point=(.1, .3), category="auto"):
        return self.call("POST", self.sid + "/score", {"category": category,
            "reference": {"reference_id": "case"}, "factors": dict(zip(CONFIG["factors"], point))}, 201)

    def verify(self, receipt, action=None, status=200):
        return self.call("POST", self.sid + "/verify", {"receipt_id": receipt["receipt_id"],
            "executed_action": action or receipt["action"], "evidence_id": "outcome",
            "observed_at": datetime.now(timezone.utc).isoformat()}, status)

    def learn(self, point=(.1, .3), category="auto"):
        return self.verify(self.score(point, category))

    def switch(self, kind="glvq", **options):
        return self.call("PUT", self.sid, dict(scorer_type=kind, **options))

    def report(self):
        return self.call("GET", self.sid + "/scorer/diagnostics")


@pytest.fixture
def desk(client, headers):
    client.app.state.fixture_plans = {"tenant-a": "business"}
    return Desk(client, headers)


@pytest.mark.parametrize("options,kind,k", [({}, "profile", 3), ({"scorer_type": "glvq"}, "glvq", 3),
    ({"scorer_type": "glvq", "prototypes_per_category": 5}, "glvq", 5)])
def test_create(desk, options, kind, k):
    config = desk.create(**options)
    assert (config["scorer_type"], config["prototypes_per_category"]) == (kind, k)


@pytest.mark.parametrize("options", [{"scorer_type": "svm"}, {"prototypes_per_category": 1},
    {"prototypes_per_category": 9}, {"prototypes_per_category": 2.5}, {"scorer_type": "glvq", "prior": [.2]}])
def test_invalid_create(desk, options):
    desk.call("POST", "", {**CONFIG, **options}, 422)


@pytest.mark.parametrize("kind,k", [("profile", 3), ("glvq", 3), ("glvq", 5)])
def test_score_contract_and_native_geometry(desk, kind, k):
    desk.create(scorer_type=kind, prototypes_per_category=k)
    score = desk.score()
    assert len(score["ranked"]) == 2 and score["ranked"][0]["action"] == score["action"]
    assert sum(r["probability"] for r in score["ranked"]) == pytest.approx(1)
    assert all(r["distance"] >= 0 for r in score["ranked"]) and score["tier"] == "SHADOW"
    scorer = desk.client.app.state.scorers["tenant-a", UUID(desk.sid[1:])]
    assert isinstance(scorer, GLVQScorer) == (kind == "glvq")
    if kind == "glvq":
        assert scorer.prototypes.shape == (2, 2, k, 2)


def test_checkpoint_retains_every_prototype_and_negative_update():
    config = SpaceCreate(**CONFIG, scorer_type="glvq", prior=np.linspace(.1, .9, 24).tolist())
    scorer = build_scorer(config)
    before = scorer.prototypes.copy()
    x = np.array([.32, .37])
    scorer.update(x, 0, 0, True, gt_action_index=0)
    after = scorer.prototypes
    for action, attracts in [(0, True), (1, False)]:
        distances = np.linalg.norm(before[0, action] - x, axis=1)
        winner = distances.argmin()
        assert (np.linalg.norm(after[0, action, winner] - x) < distances[winner]) == attracts
        assert np.array_equal(np.delete(before[0, action], winner, 0), np.delete(after[0, action], winner, 0))
    state = capture(scorer, 4)
    restored = build_scorer(config)
    restore(restored, state, mac(state, "t", "s", b"test"), "t", "s", 4, b"test")
    np.testing.assert_equal(restored.prototypes, scorer.prototypes)
    np.testing.assert_equal(restored.counts, scorer.counts)


def test_empty_diagnostics(desk):
    desk.create()
    report = desk.report()
    assert report["confidence"] == "insufficient_data"
    assert all(c["within_variance"] is None and c["estimated_patterns"] is None for c in report["categories"])


@pytest.mark.parametrize("n,confidence", [(19, "insufficient_data"), (20, "low"), (50, "high")])
def test_uniform_confidence_and_counts(desk, n, confidence):
    desk.create()
    for cat, point in [("auto", (.1, .2)), ("home", (.8, .9))]:
        for _ in range(n):
            desk.learn(point, cat)
    desk.score()
    report = desk.report()
    assert report["confidence"] == confidence and report["overall_recommendation"] == "profile"
    auto, home = report["categories"]
    assert auto["verified_count"] == home["decision_count"] == n
    assert auto["decision_count"] == n + 1 and auto["within_variance"] == 0
    assert auto["between_variance"] == pytest.approx(.1225)
    assert report["suggested_prototypes"] == 2


def test_zero_between_and_single_category(desk):
    desk.create(categories=["auto"])
    for i in range(20):
        desk.learn((i % 2, .5))
    assert desk.report()["categories"][0]["estimated_patterns"] is None


def test_no_auth_and_foreign_space(desk):
    desk.create()
    assert desk.client.get("/v1/spaces" + desk.sid + "/scorer/diagnostics").status_code == 401
    desk.call("GET", f"/{uuid4()}/scorer/diagnostics", status=404)


def test_switch_resets_all_gates_and_preserves_receipts(desk):
    desk.create()
    for cat in CONFIG["categories"]:
        for _ in range(21):
            desk.learn(category=cat)
    old = desk.score()
    assert all(g["status"] == "OPEN" for g in desk.call("GET", desk.sid + "/gate")["categories"])
    before = desk.report()["categories"]
    assert "Gate reset: all categories now CLOSED." in desk.switch()["warning"]
    assert all(g["status"] == "CLOSED" and g["verified"] == 0 for g in desk.call("GET", desk.sid + "/gate")["categories"])
    assert desk.report()["categories"] == before
    desk.verify(old, status=409)
    assert desk.learn()["learned"] is False
    assert desk.report()["scorer_type"] == "glvq"


def test_switch_noop_and_inactive_k(desk):
    desk.create()
    assert desk.switch("profile", prototypes_per_category=6)["revision"] == 0
    first = desk.switch()
    assert first["config"]["prototypes_per_category"] == 6
    assert "warning" not in desk.switch()
    assert desk.switch(prototypes_per_category=2)["revision"] == first["revision"] + 1
    assert desk.switch("profile")["config"]["scorer_type"] == "profile"


def test_durable_switch_and_learning(db_client, migrated_url):
    owner, headers = tenant(db_client)
    db_client.post("/v1/admin/set-tier", headers={"Authorization": "Bearer test-operator"},
                   json={"tenant_id": owner, "plan": "business"}).raise_for_status()
    desk = Desk(db_client, headers)
    desk.create()
    old = desk.score()
    desk.switch(prototypes_per_category=5)
    for _ in range(22):
        latest = desk.learn()
    assert latest["learned"]
    assert desk.report()["categories"][0]["decision_count"] == 23
    desk.verify(old, status=409)
    engine = create_engine(migrated_url)
    with engine.connect() as connection:
        row = connection.execute(select(spaces).filter_by(id=desk.sid[1:])).mappings().one()
        assert row["scorer_type"] == "glvq" and row["prototypes_per_category"] == 5
        assert row["tensor"] != row["tensor_cold"] and len(row["tensor"]) == 40
        assert row["scorer_runtime"]["mu"] == row["tensor"]
        assert connection.scalar(select(audit_operations.c.occurred_at).filter_by(
            tenant_id=owner, operation="SCORER_CHANGE", object_id=desk.sid[1:]))
    engine.dispose()
    assert desk.score()["tier"] != "ACT"
    desk.switch("profile")
    assert all(g["verified"] == 0 for g in desk.call("GET", desk.sid + "/gate")["categories"])


def test_durable_category_override_learns_without_invalidating_checkpoint(db_client, migrated_url):
    owner, headers = tenant(db_client)
    db_client.post("/v1/admin/set-tier", headers={"Authorization": "Bearer test-operator"},
                   json={"tenant_id": owner, "plan": "business"}).raise_for_status()
    desk = Desk(db_client, headers)
    desk.create()
    for _ in range(3):
        desk.score()
    desk.call("POST", desk.sid + "/categories/auto/scorer", {"scorer": "glvq", "prototypes": 3})
    for _ in range(22):
        verification = desk.learn()
    assert verification["learned"]
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as connection:
            runtime = connection.scalar(select(spaces.c.scorer_runtime).filter_by(id=desk.sid[1:]))
            assert isinstance(runtime, dict)
            assert set(runtime["category_prototypes"]) == {"auto"}
            prototypes = np.asarray(runtime["category_prototypes"]["auto"])
            assert prototypes.shape == (1, 2, 3, 2)
            assert np.any(prototypes != .5)
            assert runtime["applied_count"] > 0 and sum(runtime["counts"]) > 0
    finally:
        engine.dispose()
    assert desk.score()["ranked"]
    assert desk.score(category="home")["ranked"]


def cases(seed, per_mode):
    """Alternating actions around six clusters. Each action has three distinct subpatterns."""
    rng = np.random.default_rng(seed)
    rows = []
    for c, category in enumerate(CONFIG["categories"]):
        for mode, angle in enumerate(np.arange(6) * np.pi / 3):
            center = .48 + .035 * c + .36 * np.array([np.cos(angle), np.sin(angle)])
            for point in rng.normal(center, .018, size=(per_mode, 2)):
                rows.append((c, category, mode % 2, point))
    rng.shuffle(rows)
    return rows


def calibrated_priors():
    # Only the calibration split has labels here. Infer modal centers by farthest-first
    # initialization and Lloyd updates; no mode IDs or held-out points enter either model.
    training = cases(31, 12)
    profile: list[float] = []
    glvq: list[float] = []
    for c in range(2):
        for action in range(2):
            x = np.array([p for category, _, label, p in training if (category, label) == (c, action)])
            profile.extend(x.mean(axis=0))
            centers = [x[0]]
            for _ in range(2):
                nearest = np.min([np.sum((x - center) ** 2, axis=1) for center in centers], axis=0)
                centers.append(x[nearest.argmax()])
            for _ in range(5):
                group = np.argmin([np.sum((x - center) ** 2, axis=1) for center in centers], axis=0)
                centers = [x[group == i].mean(axis=0) for i in range(3)]
            glvq.extend(np.ravel(centers))
    return profile, glvq


def test_held_out_multimodal_accuracy(record_property):
    accuracy = []
    for kind, prior in zip(("profile", "glvq"), calibrated_priors()):
        scorer = build_scorer(SpaceCreate.model_validate({**CONFIG, "scorer_type": kind, "prior": prior}))
        hits = [score_factors(scorer, point, c)[0].action == CONFIG["actions"][label]
                for c, _, label, point in cases(113, 30)]
        accuracy.append(float(np.mean(hits)))
        record_property(kind + "_accuracy", accuracy[-1])
    assert accuracy[0] < .7 and accuracy[1] > .9, accuracy


def test_profile_diagnose_switch_and_verify(desk):
    profile, glvq = calibrated_priors()
    desk.create(prior=profile)
    sample = cases(54, 5)
    def exercise():
        hits = 0
        for _, cat, label, point in sample:
            receipt = desk.score(point, cat)
            action = CONFIG["actions"][label]
            hits += receipt["action"] == action
            desk.verify(receipt, action)
        return hits / len(sample)
    baseline = exercise()
    report = desk.report()
    assert report["overall_recommendation"] == "glvq" and report["suggested_prototypes"] == 8
    assert all(c["estimated_patterns"] >= 3 for c in report["categories"])
    switched = desk.switch(prior=glvq)
    assert desk.switch(prior=glvq)["revision"] == switched["revision"]
    assert exercise() > .9 and baseline < .7
    assert desk.report()["categories"][0]["verified_count"] == 60


def test_invalid_switch_is_atomic(desk):
    desk.create()
    desk.learn()
    desk.call("PUT", desk.sid, {"scorer_type": "glvq", "prior": [.1]}, 422)
    assert desk.report()["scorer_type"] == "profile"
    assert desk.call("GET", desk.sid + "/gate")["categories"][0]["verified"] == 1


def test_transfer_preserves_mapped_prototypes():
    from jm_hosted.scoring.transfer import TransferPolicy

    cfg = SpaceCreate(**CONFIG, scorer_type="glvq", prior=np.linspace(.01, .99, 24).tolist())
    target = cfg.model_copy(update={"categories": list(reversed(cfg.categories)),
                                   "factors": list(reversed(cfg.factors)), "prior": None})
    donor_scorer, recipient = build_scorer(cfg), build_scorer(target)
    recipient_id = uuid4()
    package = TransferPolicy.prepare_transfer(uuid4(), recipient_id, {
        "donor_space": cfg, "recipient_space": target, "tensor": tensor(donor_scorer)})
    TransferPolicy.apply_transfer(recipient_id, package, recipient, recipient_empty=True)
    np.testing.assert_equal(recipient.prototypes, donor_scorer.prototypes[::-1, :, :, ::-1])
    assert not TransferPolicy.validate_compatibility(cfg, SpaceCreate(**CONFIG)).compatible


def test_missing_vectors_and_degenerate_variance():
    from jm_hosted.routers.diagnostics import Moments, summarize

    cfg = SpaceCreate(**CONFIG)
    moments = {name: Moments(2) for name in cfg.categories}
    for i in range(50):
        for m in moments.values():
            m.observe(True, (i % 2, .5))
    report = summarize(cfg, moments)
    assert all(c.between_variance == 0 and c.estimated_patterns is None for c in report.categories)
    redacted = Moments(2)
    for _ in range(50):
        redacted.observe(True, None)
    report = summarize(cfg, {name: redacted for name in cfg.categories})
    assert report.confidence == "insufficient_data"
    assert all(c.verified_count == 50 and c.within_variance is None for c in report.categories)


def test_both_router_mounts(desk, monkeypatch):
    from contextlib import closing
    from pathlib import Path
    from fastapi.testclient import TestClient

    desk.create()
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from combined_app import app
    monkeypatch.setattr(app, "state", desk.client.app.state)
    with closing(TestClient(app, headers=desk.headers)) as combined:
        for client, prefix in [(desk.client, "/v1"), (combined, "/jm/v1")]:
            url = prefix + "/spaces" + desk.sid + "/scorer/diagnostics"
            assert client.get(url, headers=desk.headers).json()["scorer_type"] == "profile"


def test_postgres_switch_and_reopen(security_db):
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import create_async_engine
    from jm_hosted.storage.postgres import PostgresStore

    url, schema, _ = security_db
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    with TestClient(isolated_app(url, PostgresStore(url, engine=engine))) as client:
        owner, headers = tenant(client)
        client.post("/v1/admin/set-tier", headers={"Authorization": "Bearer test-operator"},
                    json={"tenant_id": owner, "plan": "business"}).raise_for_status()
        desk = Desk(client, headers)
        desk.create()
        desk.learn()
        old = desk.score()
        desk.switch(prototypes_per_category=5)
        desk.verify(old, status=409)
        for _ in range(21):
            result = desk.learn()
        assert result["learned"] and result["gate"]["verified"] == 21
        assert desk.report()["categories"][0]["verified_count"] == 22
        desk.switch("profile")
        assert all(g["status"] == "CLOSED" for g in desk.call("GET", desk.sid + "/gate")["categories"])


def test_inflight_score_cannot_cross_scorer_switch(db_client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from jm_hosted.storage import flows

    _, headers = tenant(db_client)
    desk = Desk(db_client, headers)
    desk.create()
    started, proceed = Event(), Event()
    rank = flows._score_pair
    def wait_for_switch(*args):
        result = rank(*args)
        started.set()
        assert proceed.wait(20)
        return result
    monkeypatch.setattr(flows, "_score_pair", wait_for_switch)
    with ThreadPoolExecutor(max_workers=1) as pool:
        response = pool.submit(desk.call, "POST", desk.sid + "/score", {
            "reference": {"reference_id": "racing"}, "category": "auto",
            "factors": {"severity": .4, "urgency": .2}}, 409)
        try:
            assert started.wait(20)
            desk.switch()
        finally:
            proceed.set()
        assert "Scorer changed" in str(response.result())
    assert desk.report()["categories"][0]["decision_count"] == 0
