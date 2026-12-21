"""Seed and verify the EB04 Enterprise Brain scenario."""
from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures.common import Data, Scenario, require, seed_cli


def seed(case: Scenario, phase: str = "full") -> Data:
    case.prepare()
    case.seed_rows()
    gates = {g["category"]: g for g in case.gates("seeded")["aviation"]}
    require(gates["routine_receipt"]["verified"] == 100 and gates["routine_receipt"]["status"] == "OPEN"
            and gates["serial_conflict"]["verified"] == 6 and gates["serial_conflict"]["status"] == "CLOSED",
            "Routine and exception evidence did not qualify independently.")
    return case.seed_ids()


def workflow(case: Scenario) -> None:
    scores = {name: case.score(case.probe("aviation", name)) for name in ("routine_receipt", "serial_conflict")}
    require(scores["routine_receipt"]["tier"] == "PROPOSE" and scores["serial_conflict"]["tier"] == "SHADOW",
            "Unexpected autonomy tier on a routine or serial-conflict receipt.")
    case.report.update(post_score=scores["routine_receipt"], scores=scores, routine_display_tier="ADVISORY")
    case.gates("after_scoring")


if __name__ == "__main__":
    sys.exit(seed_cli("eb04", seed))
