"""Entitlement boundaries through the public routers."""
from uuid import UUID, uuid4

import pytest

from jm_hosted.billing.feature_gate import FeatureGate
from jm_hosted.billing.tiers import tier
from tests.ops_helpers import account, set_plan
from tests.test_cohorts import AGENTS, data  # noqa: F401
from tests.test_expertise_policy import expertise_desk  # noqa: F401
from tests.test_expertise_scan import expertise_pilot  # noqa: F401
from tests.p3_helpers import space


@pytest.mark.parametrize("feature,path", [
    ("entity_memory", "entities/subject-one"), ("chaining", "chain"), ("cohorts", "cohorts"),
    ("drift", "drift"), ("transfer", "transfer/readiness"), ("scavenging", "expertise/demand"),
    ("uncertainty_queue", "verify/queue"), ("export_csv", "export")])
def test_free_requires_upgrade(db_client, feature, path):
    _, headers = account(db_client, "free")
    sid = space(db_client, headers)
    response = db_client.get(f"/v1/spaces/{sid}/{path}", headers=headers)
    assert response.status_code == 403
    reason = response.json()["detail"]
    assert reason == {"error": "tier_required", "current_tier": "free", "feature": feature,
                      "required_tier": "pro" if feature in {"drift", "transfer"} else "starter",
                      "upgrade_url": "/jm/brain/#pricing"}


def test_entity_admission_at_capacity(client, headers, created_space, sample_score_input):
    from dataclasses import replace
    client.app.state.fixture_plans = {"tenant-a": "starter"}
    def issue(eid):
        return client.post(f"/v1/spaces/{created_space}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
                           json={**sample_score_input, "entity_id": eid})
    assert issue("subject-zero").status_code == 201
    d = next(iter(client.app.state.decisions.values()))
    for n in range(1, 100):
        rid = UUID(int=n)
        client.app.state.decisions[rid] = replace(d, receipt_id=rid, entity_memory_id=f"subject-{n}")
    assert issue("subject-1").status_code == 201
    denied = issue("subject-new")
    assert denied.status_code == 403 and denied.json()["detail"]["error"] == "entity_limit_reached"


def test_free_chronological_queue_allowed(db_client):
    _, h = account(db_client, "free")
    sid = space(db_client, h)
    assert db_client.get(f"/v1/spaces/{sid}/verify/queue?sort=newest", headers=h).json() == []


def test_exempt_key_bypasses_only_billing(db_client):
    _, headers = account(db_client, "free")
    sid = space(db_client, headers)
    db_client.app.state.settings.jm_rate_limit_exempt_keys.add(headers["Authorization"][7:])
    assert db_client.get(f"/v1/spaces/{sid}/drift", headers=headers).status_code == 200
    assert db_client.get(f"/v1/spaces/{uuid4()}/drift", headers=headers).status_code == 404


def test_enterprise_and_unknown_entitlements():
    gate = FeatureGate()
    assert all(gate.check("Enterprise", f) for f in gate.TIER_FEATURES["pro"])
    assert gate.entity_limit("enterprise") is None and tier("enterprise").max_spaces is None
    assert tier("enterprise").decision_limit is None
    assert not gate.check("unknown", "export_csv")


def test_starter_one_alert(data):
    for agent in AGENTS[:3]:
        data.seed(agent, 1, age=8)
    assert len(data.alerts()) == 3
    set_plan(data.client, data.tid, "starter")
    assert len(data.alerts()) == 1


def test_monthly_scan_capacity_and_replay(pilot):
    d = pilot.d
    set_plan(d.client, d.tenant, "starter")
    keys = [str(uuid4()) for _ in range(5)]
    body = pilot.body()
    for key in keys:
        response = pilot.send(body, key)
        assert response.status_code == 200, response.text
    assert pilot.send(body, keys[0]).status_code == 200
    assert pilot.send(body, str(uuid4())).status_code == 429
    assert d.client.get("/v1/usage", headers=d.headers).json()["scans_this_month"] == 5


def test_starter_writers_share_last_entity_slot(db_client, migrated_url):
    from concurrent.futures import ThreadPoolExecutor
    from tests.ops_helpers import seed_decisions
    from tests.p3_helpers import score
    _, h = account(db_client, "starter")
    sid = space(db_client, h)
    seed_decisions(migrated_url, score(db_client, h, sid)["receipt_id"], 99)

    def new_subject(subject):
        return db_client.post(f"/v1/spaces/{sid}/score", headers={**h, "Idempotency-Key":str(uuid4())},
                              json={"entity_id":subject,"category":"routine","factors":{"age":0.4},
                                    "reference":{"reference_id":"capacity"}})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(new_subject, ["last-a", "last-b"]))
    assert sorted(r.status_code for r in results) == [201, 403]
    assert db_client.get("/v1/usage", headers=h).json()["entities_used"] == 100
