"""Seed and verify the EB05 Enterprise Brain scenario."""
from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures.common import Data, Scenario, require, seed_cli


def seed(case: Scenario, phase: str = "full") -> Data:
    case.prepare()
    case.seed_rows()
    gates = {g["category"]: g for g in case.gates("seeded")["payroll"]}
    shift, dispute = gates["shift_correction"], gates["pay_dispute"]
    require(shift["verified"] == 30 and shift["status"] == "CLOSED" and shift["signal"] < shift["theta"] < 1
            and dispute["verified"] == 10 and dispute["status"] == "CLOSED", "Payroll evidence boundary mismatch.")
    return case.seed_ids()


def workflow(case: Scenario) -> None:
    scores = {name: case.score(case.probe("payroll", name)) for name in ("shift_correction", "pay_dispute")}
    require(all(s["tier"] == "SHADOW" for s in scores.values()), "A closed payroll queue left shadow.")
    case.report.update(scores=scores, post_score=scores["shift_correction"])
    case.gates("after_scoring")


if __name__ == "__main__":
    sys.exit(seed_cli("eb05", seed))
