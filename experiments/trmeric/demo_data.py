"""Read the TRM experiment artifacts and project their measured results for the demo."""

from __future__ import annotations

import json
from collections import deque
from statistics import mean
from typing import Any

from experiments.trmeric import eval_harness as h
from experiments.trmeric.exp_3_conservation_gate import gate

Row = dict[str, Any]


class Portfolio:
    def __init__(self) -> None:
        self.rows = {r["id"]: r for r in h.load_data()}
        self.graph = json.loads(
            (h.ROOT / "data/dependency_graph.json").read_text("utf8")
        )
        names = (
            "ex1_learning_curve",
            "ex2_factor_discovery",
            "ex3_conservation_gate",
            "ex4_propagation",
            "ex5_transfer",
        )
        ex1, ex2, ex3, ex4, ex5 = (
            json.loads((h.RESULTS / f"{name}.json").read_text("utf8")) for name in names
        )
        if self.graph != ex4["graph"]:
            raise ValueError("Propagation results do not match the dependency graph")
        trial = ex1["runs"][0]
        point = trial["series"][-1]
        train = [self.rows[k] for k in trial["train_ids"]]
        self.model = h.PortfolioScorer(train[: point["decisions"]])
        self.warm = train[point["decisions"] : point["decisions"] + 20]
        self.gates: dict[str, dict[str, str]] = {}
        self.accuracy = {}
        for name in h.ENTERPRISES:
            self.accuracy[name] = mean(
                r["series"][-1]["gae"]["per_enterprise"][name]["accuracy"]
                for r in ex1["runs"]
            )
            self.gates[name] = {}
            for c in h.ACTIONS:
                evidence = deque(
                    p["action"] == self.rows[p["id"]]["oracle_action"]
                    for p in point["predictions"]
                    if self.rows[p["id"]]["enterprise"] == name
                    and self.rows[p["id"]]["category"] == c
                )
                self.gates[name][c] = gate(evidence)["status"]
        self.gates["NovaTech"] = {
            k: v["status"] for k, v in ex4["gates_before"].items()
        }
        self.ranks = {
            e: [{"factor": f, "importance": v["variance"][f]} for f in v["ranking"]]
            for e, v in ex2["enterprises"].items()
        }
        self.transfer = [
            dict(
                decisions=p["decisions"],
                **p["means"],
                jm=next(
                    (
                        j["accuracy"]
                        for j in ex5["jm"].get("summary", [])
                        if j["decisions"] == p["decisions"]
                    ),
                    None,
                ),
            )
            for p in ex5["summary"]
        ]
        self.stall = {
            k: ex4[k]
            for k in (
                "label",
                "root",
                "effects",
                "gates_before",
                "gates_after",
                "pooled_gates_after",
                "closed_categories",
                "direct_changed",
                "downstream_changed",
            )
        }
        self.stall["graph"] = self.graph
        timeline = ex3["timeline"]
        self.summary = {
            "EX-1": {
                "series": ex1["summary"],
                "crossing": ex1["first_above_80"],
                "seeds": len(ex1["seeds"]),
            },
            "EX-2": {"rankings": self.ranks, "trained": ex2["trained_per_enterprise"]},
            "EX-3": {
                "pre": ex3["pre"]["accuracy"],
                "post": ex3["post"]["accuracy"],
                "break_at": ex3["first_shifted_decision"],
                "latency": ex3["first_closure_latency"],
                "series": [
                    dict(
                        decisions=p["decision"],
                        accuracy=mean(
                            r["action_correct"]
                            for r in timeline[max(i - 19, 0) : i + 1]
                        ),
                    )
                    for i, p in enumerate(timeline)
                ],
            },
            "EX-4": {
                "label": ex4["label"],
                "changed": ex4["downstream_changed"],
                "total": sum(bool(r["paths"]) for r in ex4["effects"]),
                "direct_changed": ex4["direct_changed"],
                "closed_categories": ex4["closed_categories"],
            },
            "EX-5": {"series": self.transfer, "seeds": len(ex5["seeds"])},
        }
