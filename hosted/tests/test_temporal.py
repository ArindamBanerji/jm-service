from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from jm_hosted.main import create_app


def _space(client: TestClient, headers: dict[str, str]) -> str:
    response = client.post("/v1/spaces", headers=headers, json={
        "name": "temporal", "categories": ["routine"], "actions": ["a", "b"],
        "factors": ["risk"], "oracle_policy": "default"})
    assert response.status_code == 201
    return response.json()["id"]


def _window() -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    return (now - timedelta(minutes=1)).isoformat(), (now + timedelta(minutes=1)).isoformat()


def test_timeline_returns_events_in_window() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        space = _space(client, headers)
        entity = client.post("/v1/entities", headers=headers, json={
            "space_id": space, "entity_type": "customer", "state": {"tier": "a"}}).json()
        start, end = _window()
        page = client.get(f"/v1/spaces/{space}/timeline", headers=headers,
                          params={"from": start, "to": end})
    assert page.status_code == 200 and page.json()["items"][0]["entity_id"] == entity["id"]


def test_timeline_empty_window_is_empty() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        space = _space(client, headers)
        page = client.get(f"/v1/spaces/{space}/timeline", headers=headers,
                          params={"from": "2020-01-01T00:00:00Z", "to": "2020-01-02T00:00:00Z"})
    assert page.status_code == 200 and page.json()["items"] == []


def test_timeline_pagination_uses_cursor() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        space = _space(client, headers)
        for _ in range(3):
            client.post("/v1/entities", headers=headers, json={"space_id": space,
                         "entity_type": "customer", "state": {"ok": True}})
        start, end = _window()
        first = client.get(f"/v1/spaces/{space}/timeline", headers=headers,
                           params={"from": start, "to": end, "limit": 1}).json()
        second = client.get(f"/v1/spaces/{space}/timeline", headers=headers,
                            params={"from": start, "to": end, "limit": 1,
                                    "cursor": first["next_cursor"]}).json()
    assert len(first["items"]) == 1 and len(second["items"]) == 1


def test_entity_validity_returns_relationship_ranges() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        space = _space(client, headers)
        first = client.post("/v1/entities", headers=headers, json={"space_id": space,
                          "entity_type": "project", "state": {}}).json()
        second = client.post("/v1/entities", headers=headers, json={"space_id": space,
                           "entity_type": "person", "state": {}}).json()
        link = client.post(f"/v1/entities/{first['id']}/links", headers=headers,
                           json={"target_entity_id": second["id"], "link_type": "member"}).json()
        result = client.get(f"/v1/entities/{first['id']}/validity", headers=headers)
    assert result.status_code == 200 and result.json()["items"][0]["relationship_id"] == link["id"]
    assert result.json()["items"][0]["valid_to"] is None


def test_space_diff_summarizes_entities_and_relationships() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        space = _space(client, headers)
        first = client.post("/v1/entities", headers=headers, json={"space_id": space,
                          "entity_type": "project", "state": {}}).json()
        second = client.post("/v1/entities", headers=headers, json={"space_id": space,
                           "entity_type": "person", "state": {}}).json()
        client.post(f"/v1/entities/{first['id']}/links", headers=headers,
                    json={"target_entity_id": second["id"], "link_type": "member"})
        start, end = _window()
        result = client.get(f"/v1/spaces/{space}/diff", headers=headers,
                            params={"from": start, "to": end})
    assert result.status_code == 200
    assert len(result.json()["entities_added"]) == 2 and len(result.json()["relationships_changed"]) == 1


def test_diff_excludes_relationships_owned_by_another_space() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        owner = _space(client, headers)
        def create_entity(kind: str) -> str:
            response = client.post("/v1/entities", headers=headers, json={
                "space_id": owner, "entity_type": kind, "state": {}})
            assert response.status_code == 201
            return str(response.json()["id"])

        source, target = create_entity("project"), create_entity("person")
        link = client.post(f"/v1/entities/{source}/links", headers=headers,
                           json={"target_entity_id": target, "link_type": "member"})
        assert link.status_code == 201
        assert client.delete(f"/v1/spaces/{owner}", headers=headers).status_code == 204
        other = _space(client, headers)
        assert owner != other
        start, end = _window()
        result = client.get(f"/v1/spaces/{other}/diff", headers=headers,
                            params={"from": start, "to": end})
        assert result.status_code == 200
        assert result.json()["relationships_changed"] == []


def test_temporal_routes_are_tenant_scoped() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        owner = {"X-API-Key": "demo-owner-a"}
        space = _space(client, owner)
        start, end = _window()
        foreign = client.get(f"/v1/spaces/{space}/timeline", headers={"X-API-Key": "demo-owner-b"},
                             params={"from": start, "to": end})
    assert foreign.status_code == 404


def test_temporal_rejects_reversed_window() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        space = _space(client, headers)
        result = client.get(f"/v1/spaces/{space}/diff", headers=headers,
                            params={"from": "2025-01-02T00:00:00Z", "to": "2025-01-01T00:00:00Z"})
    assert result.status_code == 422


def test_sdk_temporal_methods_use_expected_routes() -> None:
    from jm_sdk.client import JMClient

    class FakeHTTP:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str, dict]] = []
        def request(self, method: str, path: str, **kwargs: object) -> dict:
            self.calls.append((method, path, dict(kwargs)))
            return {"items": [], "next_cursor": None}
        def close(self) -> None:
            pass

    client = JMClient()
    fake = FakeHTTP()
    client._http = fake  # type: ignore[assignment]
    space, entity = uuid4(), uuid4()
    start = datetime.now(timezone.utc) - timedelta(days=1)
    end = datetime.now(timezone.utc)
    client.regimes(space)
    client.timeline(space, start, end)
    client.entity_validity(entity)
    client.space_diff(space, start, end)
    client.qualification_status(space)
    client.close()
    assert [path for _, path, _ in fake.calls] == [
        f"/v1/spaces/{space}/regimes", f"/v1/spaces/{space}/timeline",
        f"/v1/entities/{entity}/validity", f"/v1/spaces/{space}/diff",
        f"/v1/spaces/{space}/qualification"]
