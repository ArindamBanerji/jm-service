"""CDK-R01 evidence reconciliation proof groups."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from experiments.cdk.evidence_reconciliation import (
    build_reconciliation,
    wilson_interval,
    write,
)


ROOT = Path(__file__).resolve().parents[2]


def _envelope() -> dict:
    return build_reconciliation()


def test_outcome_definition_consistency() -> None:
    data = _envelope()
    assert data["optimization_target"]["primary"] == ["attendance", "completed repair orders", "revenue"]
    assert data["arms"]["learning"]["group_attendance_rate"]["label"] == "group attendance rate"
    assert data["arms"]["learning"]["action_label_accuracy"]["label"] == "action-label accuracy"
    assert data["financial_claim"]["label"] == "MODELED ILLUSTRATION"


def test_ci_computation_uses_wilson_not_normal_approximation() -> None:
    data = _envelope()
    interval = data["arms"]["learning"]["group_attendance_rate"]["ci95"]
    assert interval == list(wilson_interval(12146, 15000))
    normal_half = 1.959963984540054 * ((0.8 * 0.2 / 15000) ** 0.5)
    assert abs(interval[1] - interval[0]) != 2 * normal_half
    assert data["comparison"]["attendance_delta"]["ci95_method"] == "Wilson/Newcombe"


def test_revenue_attribution_chain() -> None:
    ledger = _envelope()["revenue_ledger"]
    assert set(ledger) == {"observed_revenue", "estimated_incremental_revenue", "allocated_incremental_revenue"}
    assert ledger["observed_revenue"]["label"].startswith("Observed revenue")
    assert ledger["estimated_incremental_revenue"]["label"].startswith("Estimated incremental revenue")
    assert ledger["allocated_incremental_revenue"]["label"].startswith("Allocated incremental revenue")
    assert ledger["allocated_incremental_revenue"]["cents"] == (
        ledger["estimated_incremental_revenue"]["cents"] - ledger["allocated_incremental_revenue"]["fee_cents"]
    )


def test_every_published_ex1_metric_has_distinct_label() -> None:
    data = _envelope()
    for arm in data["arms"].values():
        assert arm["action_label_accuracy"]["label"] != arm["group_attendance_rate"]["label"]
        assert "accuracy" in arm["action_label_accuracy"]["label"]
        assert "attendance" in arm["group_attendance_rate"]["label"]
    assert data["archived_context"]["display_label"] == "group attendance rate"


def test_holdout_integrity() -> None:
    data = _envelope()
    assert data["holdout_integrity"] == {
        "scored_arm_contains_holdout_cases": False,
        "holdout_cases_have_receipts": False,
        "source": "CDK-10/result.json measured.rows",
    }
    source = json.loads((ROOT / "experiments/cdk/data/seed-42/results/CDK-10/result.json").read_text())
    rows = source["measured"]["rows"]["value"]
    assert all(row["assignment"] != "holdout" or row["receipt"] is None for row in rows)
    assert all(row["assignment"] != "holdout" for row in rows if row["verification"] == "mature")


def test_financial_reconciliation_arithmetic() -> None:
    data = _envelope()
    claim = data["financial_claim"]
    ledger = data["revenue_ledger"]
    assert claim["monthly_revenue_cents"] == ledger["estimated_incremental_revenue"]["cents"]
    assert claim["monthly_revenue_usd"] == claim["monthly_revenue_cents"] / 100
    assert ledger["allocated_incremental_revenue"]["cents"] + ledger["allocated_incremental_revenue"]["fee_cents"] == ledger["estimated_incremental_revenue"]["cents"]


def test_modeled_figures_are_marked() -> None:
    data = _envelope()
    assert data["financial_claim"]["label"] == "MODELED ILLUSTRATION"
    assert data["financial_claim"]["validated"] is False
    assert data["revenue_ledger"]["estimated_incremental_revenue"]["evidence"] == "MODELED ILLUSTRATION"
    assert data["revenue_ledger"]["allocated_incremental_revenue"]["evidence"] == "MODELED ILLUSTRATION"
    assert data["revenue_ledger"]["observed_revenue"]["evidence"] == "OBSERVED"


def test_seed_reproducibility_and_manifest_hash(tmp_path: Path) -> None:
    first = write(tmp_path)
    first_manifest = (tmp_path / "manifest.json").read_bytes()
    second = write(tmp_path)
    second_manifest = (tmp_path / "manifest.json").read_bytes()
    assert first == second
    assert first_manifest == second_manifest
    assert hashlib.sha256(first_manifest).hexdigest() == hashlib.sha256(second_manifest).hexdigest()
    manifest = json.loads(first_manifest)
    assert manifest["files"][first.name] == hashlib.sha256(first.read_bytes()).hexdigest()
