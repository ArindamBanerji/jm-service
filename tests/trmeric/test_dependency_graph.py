import json
from graphlib import TopologicalSorter

import pytest

from experiments.trmeric.generate_dependencies import Graph, generate
from experiments.trmeric.generate_initiatives import DATA_DIR


@pytest.fixture(scope="module")
def graph() -> Graph:
    return json.loads((DATA_DIR / "dependency_graph.json").read_text(encoding="utf-8"))


def test_node_count(graph: Graph) -> None:
    assert len(graph["nodes"]) == len({n["id"] for n in graph["nodes"]}) == 15


def test_edge_count(graph: Graph) -> None:
    edges = graph["edges"]
    assert len(edges) == len({(e["source"], e["target"]) for e in edges}) == 8
    assert {e["relationship"] for e in edges} == {
        "blocks",
        "feeds_data_to",
        "shares_resource_with",
    }


def test_acyclic(graph: Graph) -> None:
    sorter: TopologicalSorter[str] = TopologicalSorter()
    for node in graph["nodes"]:
        sorter.add(node["id"])
    for edge in graph["edges"]:
        sorter.add(edge["target"], edge["source"])
    assert len(tuple(sorter.static_order())) == 15


def test_root(graph: Graph) -> None:
    nodes = {n["id"]: n for n in graph["nodes"]}
    sources = {e["source"] for e in graph["edges"]}
    targets = {e["target"] for e in graph["edges"]}
    assert (
        len(nodes.keys() - sources - targets) == 7
    )  # isolated controls also have zero indegree
    roots = sources - targets
    assert len(roots) == 1
    root = roots.pop()
    assert (
        nodes[root]["enterprise"],
        nodes[root]["category"],
        nodes[root]["label"],
    ) == ("NovaTech", "tech_modernization", "SAP S/4HANA migration")
    direct = {e["target"] for e in graph["edges"] if e["source"] == root}
    assert {nodes[i]["label"] for i in direct} == {
        "Cloud infrastructure rollout",
        "Master data migration",
        "API gateway rollout",
    }
    indirect = {e["target"] for e in graph["edges"] if e["source"] in direct}
    assert sorted(nodes[i]["category"] for i in indirect) == [
        "compliance",
        "field_ops",
        "field_ops",
        "vendor_eval",
    ]


def test_edges_reference_valid_nodes(graph: Graph) -> None:
    rows = json.loads(
        (DATA_DIR / "synthetic_initiatives_350.json").read_text(encoding="utf-8")
    )
    by_id = {r["id"]: r for r in rows}
    assert generate(rows) == graph == generate(list(reversed(rows)))
    nodes = {n["id"] for n in graph["nodes"]}
    for node in graph["nodes"]:
        assert all(by_id[node["id"]][k] == v for k, v in node.items())
    assert all(e["source"] in nodes and e["target"] in nodes for e in graph["edges"])
