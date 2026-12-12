"""D03 proof groups for the holdout ledger and acceptance learning."""

from __future__ import annotations

from pathlib import Path

from experiments.cdk.fixed_ops.acceptance import run as run_acceptance
from experiments.cdk.fixed_ops.ledger import run as run_ledger


ROOT = Path(__file__).resolve().parents[2] / "experiments/cdk/data"


def test_zero_scored_holdouts() -> None:
    payload = run_ledger(42, ROOT)
    rows = payload["ledger"]
    controls = [row for row in rows if row["assignment"] == "holdout"]
    assert len(controls) == 124
    assert all(row["receipt"] is None and row["action"] is None and row["fee_cents"] == 0 for row in controls)


def test_integer_pnl_reconciles_to_catalog_values() -> None:
    payload = run_ledger(42, ROOT)
    rows = [row for row in payload["ledger"] if row["assignment"] == "scored"]
    assert len(rows) == 1116
    assert sum(row["gross_cents"] for row in rows) == 1_540_000
    assert sum(row["fee_cents"] for row in rows) == 2232
    assert sum(row["net_cents"] for row in rows) == 1_537_768
    assert all(row["net_cents"] == row["gross_cents"] - row["fee_cents"] for row in rows)


def test_safety_rendering_is_unconditional() -> None:
    payload = run_acceptance(42, ROOT)
    measured = payload["result"]["measured"]
    assert measured is not None
    assert measured["safety_visible"]["value"] == 1
    assert "safety" not in payload["result"]["catalog"]["flags"]["units"]


def test_lisa_and_dave_have_independent_line_evidence() -> None:
    payload = run_acceptance(42, ROOT)
    aliases = payload["result"]["measured"]["aliases"]["value"]
    assert [(row["name"], row["action"]) for row in aliases] == [
        ("Lisa Chen", "stage_parts_now"),
        ("Dave Marsh", "hold_parts_until_confirmed"),
    ]


def test_flag_shelf_balance_and_curve_provenance() -> None:
    payload = run_acceptance(42, ROOT)
    shelf = payload["shelf"]
    assert len(shelf) == 340
    assert sum(row["used"] for row in shelf) == 228
    assert sum(row["action"] == "stage_parts_now" for row in shelf) == 250
    assert sum(row["action"] == "hold_parts_until_confirmed" for row in shelf) == 90
    checkpoints = payload["checkpoints"]
    assert [row["decisions"] for row in checkpoints] == [20, 50, 100, 150, 200, 250, 300, 340]
    assert all(0 <= row["learner_accuracy"] <= 1 for row in checkpoints)
