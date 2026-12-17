"""Judgment-capital calculation and tenant-bound configuration contracts."""
from __future__ import annotations

from fastapi.testclient import TestClient

from jm_hosted.scoring.judgment_capital import JudgmentCapitalCalculator


def test_capital_value_uses_verified_replacement_cost() -> None:
    result = JudgmentCapitalCalculator(20, {"support": {"verified": 20, "accuracy": .8}}, replacement_cost_per_decision=75).calculate()
    assert result["capital_value"] == 1500


def test_annual_savings_reflects_learning_delta() -> None:
    result = JudgmentCapitalCalculator(20, {"support": {"verified": 20, "accuracy": .8}},
                                       accuracy_without_learning=.5, decisions_per_year=1000,
                                       cost_per_error={"support": 200}).calculate()
    assert result["annual_savings"] == 60000


def test_knowledge_at_risk_identifies_top_contributor() -> None:
    result = JudgmentCapitalCalculator(10, {"support": {"verified": 10, "accuracy": .8}},
                                       contributors={"alice": 7, "bob": 3}).calculate()
    assert result["knowledge_at_risk"] == .7


def test_custom_config_persists_and_applies(client: TestClient) -> None:
    headers = {"X-API-Key": "demo-owner-a"}
    space = client.post("/v1/spaces", headers=headers, json={
        "name": "capital", "categories": ["support"], "actions": ["yes", "no"],
        "factors": ["urgency"], "oracle_policy": "fixture",
    }).json()["id"]
    update = client.put(f"/v1/spaces/{space}/judgment-capital/config", headers=headers, json={
        "cost_per_error": {"support": 250}, "replacement_cost_per_decision": 80,
        "accuracy_without_learning": .6, "decisions_per_year": 500,
    })
    assert update.status_code == 200
    result = client.get(f"/v1/spaces/{space}/judgment-capital", headers=headers).json()
    assert result["assumptions"]["replacement_cost_per_decision"] == 80
    assert result["assumptions"]["accuracy_without_learning"] == .6


def test_zero_verified_is_safe_and_zero_value() -> None:
    result = JudgmentCapitalCalculator(0, {}).calculate()
    assert result["capital_value"] == 0
    assert result["annual_savings"] == 0
    assert result["knowledge_at_risk"] == 0


def test_capital_endpoint_is_tenant_scoped(client: TestClient) -> None:
    response = client.post("/v1/spaces", headers={"X-API-Key": "demo-owner-b"}, json={
        "name": "private", "categories": ["support"], "actions": ["yes", "no"],
        "factors": ["urgency"], "oracle_policy": "fixture",
    })
    space = response.json()["id"]
    denied = client.get(f"/v1/spaces/{space}/judgment-capital", headers={"X-API-Key": "demo-owner-a"})
    assert denied.status_code == 404


def test_estimate_label_is_always_present() -> None:
    assert JudgmentCapitalCalculator(1, {"support": .9}).calculate()["estimate"] is True


def test_growth_uses_verification_month_and_known_contributors() -> None:
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from uuid import uuid4
    from jm_hosted.routers.judgment import _capital_inputs

    receipt = uuid4()
    row = SimpleNamespace(receipt_id=receipt, category="support", agent_id=None, reference_id="case")
    total, _, contributors, months = _capital_inputs([row], {receipt: "CONFIRM"},
                                                    {receipt: datetime.now(timezone.utc)})
    assert total == 1 and contributors == {} and months == [0.0, 0.0, 1.0]
