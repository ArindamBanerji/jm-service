"""Exercise demand on both stores and compare detached geometry with ordinary issuance."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event

from jm_hosted._typing import Request
from jm_hosted.models import Ranked
from jm_hosted.routers import expertise_demand as api
from jm_hosted.routers.transfer import lookup, snapshot
from jm_hosted.scoring.expertise_geometry import (
    Calibration,
    Probe,
    boundary,
    geometry_version,
    probe,
)
from jm_hosted.scoring.uncertainty import uncertainty_score
from jm_hosted.timing import server_now
from tests.ops_helpers import account, set_plan
from tests.p3_helpers import tenant
from tests.test_expertise_policy import Desk, expertise_desk as expertise_desk


def page(d: Desk, **params: Any) -> dict[str, Any]:
    res = d.client.get(d.base + "/expertise/demand", headers=d.headers, params=params)
    assert res.status_code == 200, res.text
    return dict(res.json())


def switch(d: Desk) -> None:
    set_plan(d.client, d.tenant, "business")
    res = d.client.put(d.base, headers=d.headers, json={"scorer_type": "glvq"})
    assert res.status_code == 200, res.text


def preview(
    d: Desk, value: float = 0.3, radius: float | None = None, stale: bool = False
) -> Probe:
    async def read(*args: Any) -> Probe:
        request = Request({"type": "http", "app": d.client.app, "headers": []})
        async with snapshot(request) as session:
            space = await lookup(session, request, d.tenant, UUID(d.sid))
            assert space is not None
            bundle = (
                Calibration(
                    geometry_version(space, d.tenant, "claims"), radius, "pilot"
                )
                if radius is not None
                else None
            )
            if stale and bundle:
                bundle = replace(
                    bundle,
                    geometry=replace(bundle.geometry, revision=space.revision + 1),
                )
            return await probe(
                session, request, d.tenant, space, "claims", {"risk": value}, bundle
            )

    assert d.client.portal is not None
    return d.client.portal.call(read)


def test_all_four_demand_kinds_serialize(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    switch(desk)
    desk.policy()
    desk.score(str(uuid4()), 0.5)
    future = server_now() + timedelta(days=8)
    monkeypatch.setattr(api, "server_now", lambda: future)
    rows = page(desk)["items"]
    assert [item["kind"] for item in rows] == list(api.KINDS)
    assert rows[-1]["actions"] == ["allow", "hold"] and rows[-1]["sample_count"] == 1


def test_empty_space_has_no_zones(desk: Desk) -> None:
    desk.policy()
    assert (
        desk.client.delete("/v1/entities/" + desk.eid, headers=desk.headers).status_code
        == 204
    )
    assert page(desk)["items"] == []


def test_registered_never_scored_entity_visible(desk: Desk) -> None:
    desk.policy()
    (item,) = page(desk)["items"]
    assert (item["entity_id"], item["sample_count"], item["uncertainty"]) == (
        desk.eid,
        0,
        None,
    )


def test_far_tie_has_high_uncertainty_low_relevance(desk: Desk) -> None:
    desk.policy()
    result = preview(desk, 0.5, 0.01)
    assert uncertainty_score(r.distance for r in result.ranked) == 1
    assert result.distance == pytest.approx(0.25) and result.admitted is False


def test_glvq_boundary_uses_distinct_actions() -> None:
    def r(action: str, d: float) -> Ranked:
        return Ranked(action=action, probability=0.5, distance=d)

    assert boundary([r("a", 0.1), r("a", 0.1), r("b", 1)]) is None
    assert boundary([r("a", 0.1), r("a", 0.101), r("b", 0.102)]) == ("a", "b")


@pytest.mark.parametrize("kind", ["profile", "glvq"])
def test_snapshot_probe_matches_score_distances(desk: Desk, kind: str) -> None:
    if kind == "glvq":
        switch(desk)
    desk.policy()
    result = preview(desk, radius=1)
    assert result.admitted
    assert [r.model_dump() for r in result.ranked] == desk.score()["ranked"]


def test_scan_geometry_has_no_state_changes(desk: Desk) -> None:
    desk.policy()

    def state() -> tuple[Any, ...]:
        return (
            desk.client.get("/v1/usage", headers=desk.headers).json(),
            desk.eligibility(),
            desk.client.get(desk.base + "/gate", headers=desk.headers).json(),
            page(desk)["items"],
            len(desk.state.scorers),
            len(desk.state.decisions),
        )

    before = state()
    preview(desk)
    assert state() == before


def test_missing_calibration_abstains(desk: Desk) -> None:
    desk.policy()
    assert preview(desk).admitted is None
    assert preview(desk, radius=1, stale=True).admitted is None


def test_stale_agent_is_not_assumed_subject(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = str(uuid4())
    desk.policy()
    desk.final(desk.score(agent))
    future = server_now() + timedelta(days=8)
    monkeypatch.setattr(api, "server_now", lambda: future)
    rows = page(desk)["items"]
    (agent_row,) = [r for r in rows if r["kind"] == "inactive_agents"]
    assert agent_row["agent_id"] == agent and agent_row["last_verified_at"] is not None
    assert [r["entity_id"] for r in rows if r["kind"] == "cold_entities"] == [desk.eid]


def test_cursor_cannot_cross_tenant(desk: Desk) -> None:
    desk.policy()
    desk.score()
    first = page(desk, limit=1)
    token = first["next_cursor"]
    assert page(desk, kind="cold_entities")["items"] == first["items"]
    assert (
        desk.client.get(
            desk.base + "/expertise/demand",
            headers=desk.headers,
            params={"kind": "cold_entities", "cursor": token},
        ).status_code
        == 400
    )
    assert token and page(desk, cursor=token)["items"] == page(desk)["items"][1:]
    if desk.url:
        other, h = account(desk.client, "pro")
        desk.state.entity_feature_tenants.add(other)
    else:
        set_plan(desk.client, "tenant-b", "pro")
        desk.state.entity_feature_tenants.add("tenant-b")
        h = {"X-API-Key": "demo-owner-b"}
    res = desk.client.get(
        desk.base + "/expertise/demand", headers=h, params={"cursor": token}
    )
    assert res.status_code == 400
    desk.final(desk.score())
    assert (
        desk.client.get(
            desk.base + "/expertise/demand",
            headers=desk.headers,
            params={"cursor": token},
        ).status_code
        == 409
    )


def test_bounded_queries_for_many_entities(desk: Desk) -> None:
    desk.policy()

    def measured() -> int:
        calls = []

        def count(*args: Any) -> None:
            calls.append(1)

        if desk.url:
            engine = desk.state.store.engine.sync_engine
            event.listen(engine, "before_cursor_execute", count)
        try:
            assert len(page(desk, limit=1)["items"]) == 1
        finally:
            if desk.url:
                event.remove(engine, "before_cursor_execute", count)
        return len(calls)

    small = measured()
    for _ in range(16):
        res = desk.client.post(
            "/v1/entities",
            headers=desk.headers,
            json={
                "space_id": desk.sid,
                "entity_type": "person",
                "display_name": "Subject",
            },
        )
        assert res.status_code == 201, res.text
    assert measured() <= small + 1


def test_both_apps_mount_demand(desk: Desk) -> None:
    desk.policy()
    assert page(desk)["policy_version"] == 1
    from combined_app import app

    assert "/jm/v1/spaces/{space_id}/expertise/demand" in app.openapi()["paths"]


def test_only_latest_hundred_primary_receipts_rank_entities(desk: Desk) -> None:
    if desk.url:
        desk.state.settings.jm_rate_limit_exempt_keys.add(
            desk.headers["Authorization"].removeprefix("Bearer ")
        )
    desk.policy()
    desk.score(value=0.5)
    for _ in range(100):
        desk.score(value=0.0)
    cold, sparse = page(desk)["items"]
    assert (cold["sample_count"], cold["uncertainty"]) == (100, 0.0)
    assert (sparse["available_count"], sparse["sample_count"]) == (101, 100)


def test_erased_subject_invalidates_page_at_same_timestamp(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jm_hosted.routers import entities

    stamp = server_now()
    monkeypatch.setattr(entities, "_now", lambda: stamp)
    desk.policy()

    def register() -> str:
        res = desk.client.post(
            "/v1/entities",
            headers=desk.headers,
            json={
                "space_id": desk.sid,
                "display_name": "Subject",
                "entity_type": "person",
            },
        )
        assert res.status_code == 201
        return str(res.json()["id"])

    subject = register()
    token = page(desk, limit=1)["next_cursor"]
    assert token
    assert (
        desk.client.delete("/v1/entities/" + subject, headers=desk.headers).status_code
        == 204
    )
    register()
    res = desk.client.get(
        desk.base + "/expertise/demand", params={"cursor": token}, headers=desk.headers
    )
    assert res.status_code == 409
