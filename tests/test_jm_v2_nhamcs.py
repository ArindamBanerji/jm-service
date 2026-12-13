import json
from uuid import UUID, uuid4
from fastapi.testclient import TestClient
from jm_hosted.config import Settings
from jm_hosted.main import create_app

from experiments.jm_v2_nhamcs import ROOT, SOURCE, choose, intake, metrics, run_arm


def test_matched_held_out_visits() -> None:
    rows = json.loads((ROOT / "nhamcs_clinical_1000.json").read_text())
    readings = intake(rows, SOURCE)
    matched = [r for r in rows if r["id"] in readings]
    train = [next(r for r in matched if r["physician_action"] == a) for a in ("monitor", "escalate", "discharge")]
    test = [r for r in matched if r not in train][:3]
    assert choose(train, readings) in {"urgency", "stability"}
    raw, linked = (run_arm(train, test, readings, [.25, .5, .75], arm, "urgency") for arm in ("raw", "linked_identity"))
    assert raw == linked
    assert metrics({r["id"]: r["physician_action"] for r in test}, raw)["total"] == 3


def test_nhamcs_intake_purge() -> None:
    rows = json.loads((ROOT / "nhamcs_clinical_1000.json").read_text())
    visit, reading = next(iter(intake(rows, SOURCE).items()))
    app = create_app(in_memory=True, settings=Settings(database_url="", jm_env="development"))
    with TestClient(app, headers={"X-API-Key": "demo-owner-a"}) as client:
        sid = client.post("/v1/spaces", json={"name": "cohort", "actions": ["discharge", "monitor", "escalate"],
            "categories": ["visit"], "factors": ["urgency"], "oracle_policy": "reported"}).json()["id"]
        base = f"/v1/spaces/{sid}"
        a, b = [client.post("/v1/entities", json={"space_id": sid, "entity_type": kind, "state": state}).json()["id"]
                for kind, state in (("project", {}), ("system", reading))]
        assert client.post(f"/v1/entities/{a}/links", json={"target_entity_id": b, "link_type": "intake"}).is_success
        field = {"path": "state.urgency", "kind": "number", "minimum": 0, "maximum": 1,
                 "linked_entity": {"direction": "out", "relationship": "intake"}}
        assert client.put(base + "/entity-config", json={"fields": {"u": [field]}, "mappings": [
            {"category": "visit", "entity_type": "project", "factors": {"urgency": "u"}}]}).is_success
        score = client.post(base + "/score", headers={"Idempotency-Key": str(uuid4())},
            json={"entity_id": a, "category": "visit", "reference": {"reference_id": visit}})
        rid = UUID(score.json()["receipt_id"])
        assert app.state.decisions[rid].factors == (reading["urgency"],)
        assert client.delete(f"/v1/entities/{b}").is_success
        assert rid not in app.state.decisions
