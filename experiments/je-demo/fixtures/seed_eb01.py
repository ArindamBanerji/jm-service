"""Seed and verify the EB01 Enterprise Brain scenario."""
from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures.common import Data, Scenario, require, seed_cli


def seed(case: Scenario, phase: str = "full") -> Data:
    case.prepare()
    case.seed_rows()
    readiness = case.api.call("GET", case.path("donor", "transfer/readiness"))
    case.report["donor_readiness"] = readiness
    require(readiness["verified_count"] == 50 and readiness["transfer_ready"] and readiness["accuracy"] == 0.8,
            "The donor did not qualify on the 50 claim outcomes.")
    case.gates("seeded")
    return case.seed_ids()


def workflow(case: Scenario) -> None:
    donor, recipient = case.spaces["donor"], case.spaces["recipient"]
    preview = case.api.call("GET", case.path("donor", "transfer/preview"), params={"target": recipient})
    payload = {**case.data["transfer_payload"], "donor_space_id": donor}
    probe = case.probe("donor")
    trained = case.score(probe)
    applied = case.api.call("POST", case.path("recipient", "transfer/apply"), payload)
    result = case.score(probe, role="recipient")
    gates = case.gates("after_transfer")["recipient"]
    require(applied["applied"] and all(g["status"] == "CLOSED" and g["verified"] == 0 for g in gates),
            "The transfer did not leave all recipient gates closed and empty.")
    require(result["tier"] == "SHADOW" and result["ranked"] == trained["ranked"],
            "Transferred rankings differ on identical factors.")
    case.report.update(post_score=result, transfer={"centroids": preview["will_transfer"]["centroid_count"],
                       "recipient_gate": "CLOSED", "applied": applied, "donor_score": trained})


if __name__ == "__main__":
    sys.exit(seed_cli("eb01", seed))
