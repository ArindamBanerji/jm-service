from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text


def entity(client: TestClient, headers: dict[str, str], space: str, kind: str, **state: float) -> str:
    response = client.post("/v1/entities", headers=headers, json={"entity_type": kind, "space_id": space, "state": state})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def link(client: TestClient, headers: dict[str, str], a: str, b: str, kind: str) -> Any:
    return client.post(f"/v1/entities/{a}/links", headers=headers,
                       json={"target_entity_id": b, "link_type": kind, "metadata": {"level": 1}})


def test_racing_parents_and_cycle(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    a, b, c = [entity(client, headers, created_space, "project") for _ in range(3)]
    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda peer: link(client, headers, a, peer, "parent"), (b, c)))
    assert sorted(r.status_code for r in outcomes) == [201, 409]
    first = next(r.json() for r in outcomes if r.status_code == 201)
    assert link(client, headers, first["target_entity_id"], a, "parent").status_code == 409
    assert client.get(f"/v1/entities/{a}", headers=headers).json()["revision"] == 2


def test_scoped_pages(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    a = entity(client, headers, created_space, "project")
    people = [entity(client, headers, created_space, "person") for _ in range(2)]
    ids = sorted(link(client, headers, a, b, "member").json()["id"] for b in people)
    path = f"/v1/entities/{a}/links/page"
    params = {"direction": "out", "relationship": "member", "limit": "1"}
    first = client.get(path, headers=headers, params=params).json()
    assert first["items"][0]["id"] == ids[0]
    params["cursor"] = first["next_cursor"]
    assert client.get(path, headers=headers, params=params).json()["items"][0]["id"] == ids[1]
    params["direction"] = "in"
    assert client.get(path, headers=headers, params=params).status_code == 422


def test_seek_indexes_in_both_directions(migrated_url: str) -> None:
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as conn:
            for direction, endpoint in (("out", "source_entity_id"), ("in", "target_entity_id")):
                plan = conn.execute(text(f"EXPLAIN QUERY PLAN SELECT id FROM entity_links WHERE tenant_id=:t "
                    f"AND {endpoint}=:e AND link_type=:r AND id>:cursor ORDER BY id LIMIT 33"),
                    dict(t="t", e="e", r="member", cursor="c")).all()
                assert f"edge_{direction}_typed" in str(plan)
                assert "TEMP B-TREE" not in str(plan)
    finally:
        engine.dispose()


def test_hierarchy_rejects_unprovable_depth(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    nodes = [entity(client, headers, created_space, "project") for _ in range(11)]
    for child, parent in zip(nodes[1:10], nodes[:9]):
        assert link(client, headers, child, parent, "parent").is_success
    assert link(client, headers, nodes[10], nodes[9], "parent").status_code == 422
    assert link(client, headers, nodes[10], nodes[0], "intake").status_code == 422
