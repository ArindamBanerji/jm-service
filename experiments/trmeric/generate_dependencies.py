"""Build the propagation DAG from the generated Trmeric initiative fixture."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from .generate_initiatives import Initiative

DATA_DIR = Path(__file__).resolve().parent / "data"
ROOT = "SAP S/4HANA migration"
LINKS = (
    (ROOT, "Cloud infrastructure rollout", "blocks"),
    (ROOT, "Master data migration", "blocks"),
    (ROOT, "API gateway rollout", "blocks"),
    ("API gateway rollout", "Dispatch routing integration", "feeds_data_to"),
    ("API gateway rollout", "Crew scheduling integration", "feeds_data_to"),
    ("Master data migration", "Audit evidence reconciliation", "feeds_data_to"),
    ("Cloud infrastructure rollout", "Cloud services renewal", "blocks"),
    (
        "Cloud infrastructure rollout",
        "Crew scheduling integration",
        "shares_resource_with",
    ),
)
# Standalone control cases include projects outside the NovaTech portfolio.
CONTROLS = (
    ("NovaTech", "Network segmentation"),
    ("NovaTech", "Mobile inspection rollout"),
    ("GreenScale", "Environmental permit review"),
    ("GreenScale", "Access certification"),
    ("GreenScale", "Telemetry provider selection"),
    ("FieldForce", "Spare parts allocation"),
    ("FieldForce", "Work order intake"),
)


class Node(TypedDict):
    id: str
    enterprise: str
    category: str
    label: str


class Edge(TypedDict):
    source: str
    target: str
    relationship: str


class Graph(TypedDict):
    nodes: list[Node]
    edges: list[Edge]


def generate(initiatives: list[Initiative]) -> Graph:
    """Resolve semantic project references against the input portfolio, preserving its IDs."""
    by_project = {(r["enterprise"], r["label"]): r for r in initiatives}
    if len(by_project) != len(initiatives):
        raise ValueError("Each initiative label must be unique within its enterprise")
    connected = dict.fromkeys(
        label for source, target, _ in LINKS for label in (source, target)
    )
    projects = [("NovaTech", label) for label in connected] + list(CONTROLS)
    nodes: list[Node] = []
    for key in projects:
        row = by_project[key]
        nodes.append(
            Node(
                id=row["id"],
                enterprise=row["enterprise"],
                category=row["category"],
                label=row["label"],
            )
        )
    edges = [
        Edge(
            source=by_project["NovaTech", source]["id"],
            target=by_project["NovaTech", target]["id"],
            relationship=relationship,
        )
        for source, target, relationship in LINKS
    ]
    return Graph(nodes=nodes, edges=edges)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", type=Path, default=DATA_DIR / "synthetic_initiatives_350.json"
    )
    parser.add_argument("--out", type=Path, default=DATA_DIR / "dependency_graph.json")
    args = parser.parse_args()
    graph = generate(json.loads(args.input.read_text(encoding="utf-8")))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(graph, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        f"Wrote {len(graph['nodes'])} nodes and {len(graph['edges'])} edges to {args.out}"
    )


if __name__ == "__main__":
    main()
