"""Seed and verify the EB03 Enterprise Brain scenario."""
from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures.common import Data, Scenario, require, seed_cli


def seed(case: Scenario, phase: str = "full") -> Data:
    case.prepare()
    call = case.api.call
    for spec in case.data["entities"]:
        created = call("POST", "/entities", {**spec, "space_id": case.spaces["buyer"]})
        case.entities.append(created["id"])
    supplier, item = case.entities
    link = call("POST", f"/entities/{supplier}/links", {"target_entity_id": item, "link_type": case.data["link_type"],
                                                       "metadata": case.data["link_metadata"]})
    require(any(x["id"] == link["id"] for x in call("GET", f"/entities/{supplier}/links")), "Missing supplier-item link.")
    case.report.update(entity_link=link, chain_ids=[], seed_handoffs=[])
    for edge in case.data["chains"]:
        chain = call("POST", case.path(edge["source"], "chain"), {"target_space_id": case.spaces[edge["target"]],
                                                                 "factor_mapping": edge["factor_mapping"]})
        case.report["chain_ids"].append(chain["chain_id"])
    latest = {}
    for row in case.data["decisions"]:
        row["tags"] = [e["external_key"] for e in case.data["entities"]]
        score, verified = case.decide(row)
        case.record(row, (score, verified))
        latest[row["space"]] = (row, score, verified)
    for edge in case.data["chains"]:
        source, target = edge["source"], edge["target"]
        row, score, verified = latest[source]
        require(case.data["spaces"][target]["name"] in verified["propagated_to"], "No verified handoff to " + target)
        history = call("GET", case.path(source, "chain/history"))["events"]
        source_factor, target_factor = next(iter(edge["factor_mapping"].items()))
        expected = {target_factor: row["factors"][source_factor]}
        event = next((e for e in history if e["receipt_id"] == score["receipt_id"] and
                      e["target_space_id"] == case.spaces[target]), None)
        downstream = latest[target][1]
        require(event and event["status"] == "success" and event["factors_written"] == expected
                and downstream["propagated_factors"] == expected, "Unverified chain mapping to " + target)
        case.report["seed_handoffs"].append({"reference_id": row["reference_id"], "source": source,
                                             "target": target, "event": event, "downstream_score": downstream})
    case.gates("seeded")
    return case.seed_ids()


def workflow(case: Scenario) -> None:
    buyer = case.probe("buyer")
    score, verified = case.decide(buyer)
    case.record(buyer, (score, verified))
    ap = dict(case.probe("ap"), reference_id=buyer["reference_id"])
    ap["factors"] = {**ap["factors"], "invoice_match": 0.0}
    downstream = case.score(ap)
    history = case.api.call("GET", case.path("buyer", "chain/history"))["events"]
    event = next((e for e in history if e["receipt_id"] == score["receipt_id"]), None)
    expected = {"invoice_match": buyer["factors"]["pack_factor"]}
    require(case.data["spaces"]["ap"]["name"] in verified["propagated_to"] and event and event["status"] == "success"
            and event["factors_written"] == expected and downstream["propagated_factors"] == expected,
            "AP failed to consume the verified buyer factor for this reference.")
    case.report.update(post_score=downstream, propagation={"verified": verified, "event": event, "ap_score": downstream})
    case.gates("after_propagation")


if __name__ == "__main__":
    sys.exit(seed_cli("eb03", seed))
