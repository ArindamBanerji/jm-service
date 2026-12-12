"""Score matched initiatives before and after a simulated dependency stall."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import defaultdict, deque
from graphlib import TopologicalSorter
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.trmeric import eval_harness as h
from experiments.trmeric.exp_3_conservation_gate import WINDOW, gate
from experiments.trmeric.generate_initiatives import decide

LABEL = "Simulated — JM v3 Roadmap"
GRAPH = h.ROOT / "data" / "dependency_graph.json"
WEIGHTS = {"blocks": 1.0, "feeds_data_to": 0.75, "shares_resource_with": 0.5}


def propagation(graph: h.Row, root: str) -> dict[str, list[h.Row]]:
    """Enumerate bounded directed paths, retaining provenance for shared targets."""
    nodes = {n["id"] for n in graph["nodes"]}
    parents: dict[str, list[str]] = {node: [] for node in nodes}
    edges: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for edge in graph["edges"]:
        src, dst = edge["source"], edge["target"]
        if src not in nodes or dst not in nodes:
            raise ValueError("Unknown graph endpoint")
        weight = edge["weight"] if "weight" in edge else WEIGHTS[edge["relationship"]]
        if not 0 <= weight <= 1:
            raise ValueError("Dependency weight must be in [0,1]")
        parents[dst].append(src)
        edges[src].append((dst, weight))
    if [n for n in nodes if edges[n] and not parents[n]] != [root]:
        raise ValueError("Expected the SAP migration as the sole connected root")
    paths: dict[str, list[h.Row]] = {root: [dict(nodes=[root], weight=1.0)]}
    for src in TopologicalSorter(parents).static_order():
        for path in paths.get(src, []):
            depth = len(path["nodes"])
            if depth > 3:
                continue
            for dst, weight in edges[src]:
                cumulative = path["weight"] * weight
                paths.setdefault(dst, []).append(
                    dict(
                        nodes=[*path["nodes"], dst],
                        weight=cumulative,
                        impact=cumulative / depth,
                    )
                )
    del paths[root]
    if len(paths) > 10 or sum(len(p) for p in paths.values()) > 100:
        raise ValueError("Roadmap propagation budget exceeded")
    return paths


def run(seed: int = 42) -> h.Row:
    graph = json.loads(GRAPH.read_text(encoding="utf-8"))
    rows = {r["id"]: r for r in h.load_data()}
    (root,) = [n["id"] for n in graph["nodes"] if n["label"] == "SAP S/4HANA migration"]
    paths = propagation(graph, root)
    graph_ids = {n["id"] for n in graph["nodes"]}
    eligible = [
        r
        for k, r in rows.items()
        if r["enterprise"] == "NovaTech" and k not in graph_ids
    ]
    train = random.Random(seed).sample(eligible, 100)
    windows: dict[str, deque[bool]] = {c: deque(maxlen=WINDOW) for c in h.ACTIONS}
    for i, r in enumerate(train):
        action = h.PortfolioScorer(train[:i]).predict(r).action
        windows[r["category"]].append(action == r["oracle_action"])
    scorer = h.PortfolioScorer(train)
    gates_before = {c: gate(w) for c, w in windows.items()}
    root_category = rows[root]["category"]
    root_prediction = scorer.predict(rows[root]).action
    root_confirmed = root_prediction == "defer"
    windows[root_category].append(root_confirmed)
    affected = {rows[k]["category"] for k in paths} | {root_category}
    # A changed dependency regime has its own evidence cohort. Only the root
    # has a verified post-stall action; rescoring a child supplies no evidence.
    post_gates = dict(gates_before)
    for c in affected:
        post_gates[c] = gate(deque([root_confirmed] if c == root_category else []))
    effects = []
    for n in graph["nodes"]:
        k = n["id"]
        if k == root:
            continue
        r = rows[k]
        candidates = sorted(paths.get(k, []), key=lambda p: p["nodes"])
        impact = max((p["impact"] for p in candidates), default=0.0)
        factors = r["factors"].copy()
        factors["technical_risk"] = min(1.0, factors["technical_risk"] + impact)
        factors["sponsor_engagement"] = max(0.0, factors["sponsor_engagement"] - impact)
        baseline = scorer.predict(r)
        updated = scorer.predict(dict(r, factors=factors))
        oracle, _ = decide(r["enterprise"], r["category"], factors)
        effects.append(
            dict(
                **n,
                paths=candidates,
                impact=impact,
                direct=any(len(p["nodes"]) == 2 for p in candidates),
                pre_factors=r["factors"],
                post_factors=factors,
                independent=baseline._asdict(),
                propagated=updated._asdict(),
                changed=baseline.action != updated.action,
                fixture_action=r["oracle_action"],
                simulated_post_action=oracle,
            )
        )
    downstream = [e for e in effects if e["paths"]]
    return dict(
        experiment="EX-4",
        label=LABEL,
        seed=seed,
        training_ids=[r["id"] for r in train],
        graph=graph,
        graph_sha256=hashlib.sha256(GRAPH.read_bytes()).hexdigest(),
        default_weights=WEIGHTS,
        actions=h.ACTIONS,
        impact_rule="Product of path edge weights divided by hop count; strongest path per target.",
        root=dict(
            id=root,
            decision=101,
            fixture_action=rows[root]["oracle_action"],
            planned="approve",
            verified="defer",
            prediction=root_prediction,
        ),
        effects=effects,
        direct_changed=sum(e["changed"] and e["direct"] for e in downstream),
        downstream_changed=sum(e["changed"] for e in downstream),
        paired_downstream_accuracy={
            arm: h.rate(
                sum(e[arm]["action"] == e["simulated_post_action"] for e in downstream),
                len(downstream),
            )
            for arm in ("independent", "propagated")
        },
        gate_policy="Separate evidence cohort for newly stalled dependencies. Only the root has verified evidence.",
        gates_before=gates_before,
        gates_after=post_gates,
        pooled_gates_after={c: gate(w) for c, w in windows.items()},
        closed_categories=[
            c
            for c in h.ACTIONS
            if gates_before[c]["status"] == "OPEN"
            and post_gates[c]["status"] == "CLOSED"
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = run()
    print(LABEL)
    print("Downstream initiative            Impact   Independent -> Propagated")
    for e in result["effects"]:
        if e["paths"]:
            print(
                f"{e['label']:32} {e['impact']:.3f}    {e['independent']['action']} -> {e['propagated']['action']}"
            )
    print("Categories closing in the stalled regime:", result["closed_categories"])
    if args.json:
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(12, 7))
        nodes = result["graph"]["nodes"]
        levels = {result["root"]["id"]: 0}
        levels.update(
            {
                e["id"]: min((len(p["nodes"]) - 1 for p in e["paths"]), default=3)
                for e in result["effects"]
            }
        )
        coords = {}
        for depth in range(4):
            col = [n for n in nodes if levels[n["id"]] == depth]
            for i, n in enumerate(col):
                coords[n["id"]] = (depth, (i + 0.5) / len(col))
        for edge in result["graph"]["edges"]:
            ax.annotate(
                "",
                xy=coords[edge["target"]],
                xytext=coords[edge["source"]],
                arrowprops=dict(arrowstyle="-|>", color="0.55", shrinkA=25, shrinkB=28),
            )
        changes = {e["id"] for e in result["effects"] if e["changed"]}
        for n in nodes:
            x, y = coords[n["id"]]
            ax.text(
                x,
                y,
                n["label"].replace(" ", "\n", 1),
                ha="center",
                va="center",
                bbox=dict(
                    boxstyle="round,pad=.35",
                    fc="#ffdfb5" if n["id"] in changes else "#ecf4f6",
                    ec="0.55",
                ),
            )
        for i, title in enumerate(
            ("Stall", "Direct", "Indirect", "Independent controls")
        ):
            ax.text(i, 1.03, title, ha="center", weight="bold")
        ax.set(
            xlim=(-0.5, 3.5),
            ylim=(0, 1.12),
            title=f"{LABEL}\nOrange indicates a changed recommended action",
        )
        ax.axis("off")
        fig.tight_layout()
        h.write_result("ex4_propagation", result, fig, __file__)
        plt.close(fig)


if __name__ == "__main__":
    main()
