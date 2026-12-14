"""Production replay evidence and adapter integration regressions."""
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from jm_sdk.errors import JMConnectionError

from experiments.cdk.fixed_ops.live_adapter import FixedOpsAdapter, VerifyInput, create_app
from tests.cdk.test_live_adapter import fixed_request

DATA = Path(__file__).resolve().parents[2] / "experiments/cdk/frontend/src/data"


def test_evidence_contract() -> None:
    data = json.loads((DATA / "fixed_ops.json").read_bytes())
    assert len({row["store"] for row in data["storeGates"]}) == 5
    assert [row["state"] for row in data["storeGates"]] == data["scenarios"][0]["storeGates"]
    for arm, bounds in data["r01"]["confidenceIntervals"].items():
        assert bounds[0] < data["r01"]["attendance"][arm] < bounds[1]
    assert set(data["r02"]["stores"]) == {"bayshore", "ridgeline"}
    transfer = data["transferIntelligence"]
    assert round(transfer["meanAdvantagePp"][transfer["checkpoints"].index(10)], 1) == 36.7
    months = data["economics"]["months"]
    assert [months[0]["net"], months[-1]["net"]] == [20616.53, 23690.42]
    for run in data["drift"]["runs"]:
        states = [point["gates"]["recall"]["state"] for point in run["checkpoints"]]
        assert "CLOSED" in states and states[-1] == "OPEN"
    recall = json.loads((DATA / "evidence.json").read_bytes())["EX-7"]
    completion = next(metric for metric in recall["metrics"] if metric["name"] == "60-day completion")
    assert all(0 < completion[arm]["mean"] < 1 for arm in ("learning", "control"))


def test_live_outage_serves_fixture_receipt() -> None:
    class Offline:
        def score(self, **kwargs: Any) -> dict[str, Any]:
            raise JMConnectionError("offline")

        def verify(self, **kwargs: Any) -> dict[str, Any]:
            raise AssertionError("a replay receipt must verify locally")

    with TestClient(create_app(FixedOpsAdapter(replay=False, client=Offline()))) as client:
        scored = client.post("/cdk/live/fixed-ops/score", json=fixed_request().model_dump()).json()
        assert scored["replay"] and scored["recommended"] == "offer_better_slot"
        result = client.post("/cdk/live/fixed-ops/verify", json=dict(receipt_id=scored["receipt_id"],
                             outcome_ref="ro", executed_action=scored["recommended"], idempotency_key="v"))
        assert result.json()["replay"]
    with TestClient(create_app(FixedOpsAdapter())) as client:
        assert client.get("/cdk/live/fixed-ops/health").json() == {"adapter": "ok", "jm": "disabled"}
        client.post("/cdk/live/fixed-ops/warmup")
        client.post("/cdk/live/fixed-ops/warmup")
        assert len(client.get("/cdk/live/fixed-ops/spaces").json()["spaces"]) == 1


def test_live_verification_uses_upstream_verdict() -> None:
    class Connected:
        def score(self, **kwargs: Any) -> dict[str, Any]:
            assert kwargs["case_id"] == "case-1" and len(kwargs["factors"]) == 6
            return {"receipt_id": "live-1", "action": "offer_better_slot"}

        def verify(self, **kwargs: Any) -> dict[str, Any]:
            return {"verdict": "NO_LABEL", "learned": False}

    adapter = FixedOpsAdapter(replay=False, client=Connected())
    scored = adapter.score(fixed_request())
    result = adapter.verify(VerifyInput(receipt_id=scored["receipt_id"], executed_action="offer_better_slot",
                                        outcome_ref="ro", idempotency_key="verify"))
    assert result["verdict"] == "NO_LABEL" and result["learned"] is False


def test_warmup_reuses_or_creates_compatible_jm_spaces(monkeypatch: Any) -> None:
    from types import SimpleNamespace
    from uuid import uuid4

    from experiments.cdk.fixed_ops import live_adapter
    from experiments.cdk.fixed_ops.contracts import ACTIONS, CATEGORIES, FACTORS

    class Spaces:
        def __init__(self) -> None:
            self.created: list[str] = []
            self.existing = SimpleNamespace(id=uuid4(), config=SimpleNamespace(
                name="cdk-fixed-ops-attendance", categories=list(CATEGORIES),
                actions=list(ACTIONS["attendance"]), factors=list(FACTORS["attendance"])))

        def list_spaces(self, cursor: str | None = None, limit: int = 50) -> Any:
            return SimpleNamespace(items=[self.existing] if cursor else [], next_cursor=None if cursor else "next")

        def create_space(self, name: str, categories: list[str], actions: list[str], factors: list[str]) -> Any:
            assert (categories, actions, factors) == (list(CATEGORIES), list(ACTIONS["acceptance"]), list(FACTORS["acceptance"]))
            self.created.append(name)
            return SimpleNamespace(id=uuid4())

    sdk = Spaces()
    monkeypatch.setenv("JM_API_KEY", "fixture")
    monkeypatch.delenv("CDK_DEMO_SPACE_ID", raising=False)
    monkeypatch.delenv("CDK_ACCEPTANCE_SPACE_ID", raising=False)
    monkeypatch.setattr(live_adapter, "JMClient", lambda **kwargs: sdk)
    adapter = FixedOpsAdapter(replay=False)
    assert adapter.health()["jm"] == "reachable"
    assert adapter.warmup()["space_id"] == str(sdk.existing.id)
    assert adapter.warmup("CDK-11") == adapter.warmup("CDK-11")
    assert sdk.created == ["cdk-fixed-ops-acceptance"]


def test_idempotent_requests_cannot_change_cases_or_outcomes() -> None:
    with TestClient(create_app(FixedOpsAdapter())) as client:
        path = "/cdk/live/fixed-ops/"
        request = fixed_request().model_dump()
        receipt = client.post(path + "score", json=request).json()
        assert client.post(path + "score", json=request).json() == receipt
        assert client.post(path + "score", json={**request, "case_id": "different"}).status_code == 409
        outcome = {"idempotency_key": "verify", "receipt_id": receipt["receipt_id"],
                   "executed_action": receipt["recommended"], "outcome_ref": "original"}
        verified = client.post(path + "verify", json=outcome)
        assert verified.status_code == 200
        assert client.post(path + "verify", json=outcome).json() == verified.json()
        assert client.post(path + "verify", json={**outcome, "outcome_ref": "different"}).status_code == 409
        assert client.post(path + "verify", json={**outcome, "executed_action": "invalid"}).status_code == 422
