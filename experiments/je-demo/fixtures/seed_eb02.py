"""Seed and verify the EB02 Enterprise Brain scenario."""
from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures.common import Data, Scenario, require, seed_cli


def seed(case: Scenario, phase: str = "full") -> Data:
    case.prepare()
    case.seed_rows()
    gates = case.gates("seeded")
    require(sum(g["verified"] for g in gates["old_policy"]) == 50 and
            any(g["status"] == "OPEN" for g in gates["old_policy"]), "Old policy is unqualified.")
    require(all(g["verified"] == 0 and g["status"] == "CLOSED" for g in gates["new_policy"]),
            "New policy inherited evidence.")
    return case.seed_ids()


def workflow(case: Scenario) -> None:
    probe = case.probe("old_policy")
    routes = {}
    for role, day in case.data["route_dates"].items():
        result = case.score(probe, as_of=day)
        require(result["routed_space_id"] == case.spaces[role], "Incorrect policy selection for " + day)
        routes[role] = {"date": day, "score": result}
    require(routes["new_policy"]["score"]["tier"] == "SHADOW", "New policy was not in shadow.")
    case.report.update(routes=routes, post_score=routes["new_policy"]["score"])
    case.gates("after_routing")


if __name__ == "__main__":
    sys.exit(seed_cli("eb02", seed))
