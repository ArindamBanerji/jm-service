"""Prove shadow isolation, atomic budgets, scoped replay and erasure over the API."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import create_engine, select

from jm_hosted.db.models import (
    decisions,
    expertise_capacity,
    expertise_hints,
    expertise_replays,
)
from jm_hosted.main import create_app
from jm_hosted.routers import expertise_ingest, expertise_scan
from tests.ops_helpers import set_plan
from tests.p3_helpers import tenant
from tests.test_expertise_policy import Desk, expertise_desk as expertise_desk
from tests.test_expertise_scan import Pilot, configure_pilot, expertise_pilot as expertise_pilot
from tests.test_security import security_db as security_db


def selection(report: dict[str, Any], index: int = 0) -> dict[str, str]:
    return dict(
        scan_id=report["scan_id"], candidate_id=report["items"][index]["candidate_id"]
    )


def post(
    d: Desk,
    pair: dict[str, str],
    key: str | None = None,
    headers: dict[str, str] | None = None,
) -> Response:
    return d.client.post(
        d.base + "/expertise/ingest",
        json=pair,
        headers={
            **(d.headers if headers is None else headers),
            "Idempotency-Key": key if key is not None else str(uuid4()),
        },
    )


def used(d: Desk) -> int:
    return int(d.client.get("/v1/usage", headers=d.headers).json()["scored"])


def test_ingest_requires_owner_and_uuid(pilot: Pilot) -> None:
    d = pilot.d
    pair = selection(pilot.scan())
    assert post(d, pair, "bad").status_code == 422
    assert (
        d.client.post(
            d.base + "/expertise/ingest", json=pair, headers=d.headers
        ).status_code
        == 422
    )
    if d.url:
        verifier = d.client.post(
            f"/v1/tenants/{d.tenant}/keys", headers=d.headers, json={"role": "verifier"}
        ).json()["api_key"]
        assert (
            post(d, pair, headers={"Authorization": "Bearer " + verifier}).status_code
            == 403
        )
    assert used(d) == 0


def test_preview_only_accepts_stored_candidate(pilot: Pilot) -> None:
    p = selection(pilot.scan())
    assert post(pilot.d, {**p, "candidate_id": str(uuid4())}).status_code == 404
    assert post(pilot.d, {**p, "auto_verify": "true"}).status_code == 422
    rejected = selection(pilot.scan(pilot.body(pilot.row(-1))))
    assert post(pilot.d, rejected).status_code == 422


def test_wrong_tenant_preview_is_hidden(pilot: Pilot) -> None:
    d = pilot.d
    p = selection(pilot.scan())
    if d.url:
        other, headers = tenant(d.client)
    else:
        other, headers = "tenant-b", {"X-API-Key": "demo-owner-b"}
    set_plan(d.client, other, "pro")
    d.state.entity_feature_tenants.add(other)
    assert post(d, p, headers=headers).status_code == 404
    assert used(d) == 0


def test_changed_request_key_payload_conflicts(pilot: Pilot) -> None:
    r, key = pilot.scan(pilot.body(pilot.row(), pilot.row())), str(uuid4())
    first = post(pilot.d, selection(r), key)
    assert first.status_code == 201, first.text
    assert post(pilot.d, selection(r), key).json() == first.json()
    assert post(pilot.d, selection(r, 1), key).status_code == 409
    assert used(pilot.d) == 1


def test_duplicate_source_across_scans_returns_receipt(pilot: Pilot) -> None:
    first = post(pilot.d, selection(pilot.scan()))
    assert first.status_code == 201, first.text
    again = post(pilot.d, selection(pilot.scan(pilot.body(pilot.row(30, "percent")))))
    assert again.status_code == 201 and again.json() == first.json()
    assert (
        post(pilot.d, selection(pilot.scan(pilot.body(pilot.row(0.8))))).status_code
        == 409
    )
    assert used(pilot.d) == 1


def test_stale_snapshot_demands_rescan(pilot: Pilot) -> None:
    p = selection(pilot.scan())
    pilot.bundle["radius"]["claims"] += 1
    assert post(pilot.d, p).status_code == 409 and used(pilot.d) == 0


def test_graduated_between_scan_and_commit_conflicts(pilot: Pilot) -> None:
    p = selection(pilot.scan())
    for _ in range(5):
        pilot.d.final(pilot.d.score())
    res = post(pilot.d, p)
    assert res.status_code == 409 and used(pilot.d) == 5


def test_parallel_writers_share_last_daily_slot(pilot: Pilot) -> None:
    d = pilot.d
    r = pilot.scan(pilot.body(*[pilot.row()] * 6))
    for i in range(4):
        assert post(d, selection(r, i)).status_code == 201
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda i: post(d, selection(r, i)), [4, 5]))
    assert sorted(reply.status_code for reply in replies) == [201, 429]
    assert (
        int(
            next(reply for reply in replies if reply.status_code == 429).headers[
                "Retry-After"
            ]
        )
        > 0
    )
    assert used(d) == 5


def test_failed_commit_leaves_no_charge_or_receipt(
    pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = selection(pilot.scan())

    async def fail(*args: Any, **kwargs: Any) -> None:
        raise HTTPException(503, "injected commit failure")

    with monkeypatch.context() as patch:
        patch.setattr(expertise_ingest, "bind", fail)
        assert post(pilot.d, p).status_code == 503
    assert used(pilot.d) == 0
    if pilot.d.url:
        engine = create_engine(pilot.d.url)
        with engine.connect() as c:
            assert all(
                not c.execute(select(t)).first()
                for t in (expertise_capacity, expertise_hints, expertise_replays)
            )
        engine.dispose()
    else:
        assert {k[0] for k in pilot.d.state.expertise_records} == {"expertise_scans"}
    assert post(pilot.d, p).status_code == 201 and used(pilot.d) == 1


def test_retry_after_restart_charges_once(pilot: Pilot) -> None:
    d = pilot.d
    pair, key = selection(pilot.scan()), str(uuid4())
    first = post(d, pair, key)
    assert first.status_code == 201
    if d.url:
        with TestClient(create_app()) as restarted:
            app: Any = restarted.app
            app.state.entity_feature_tenants.add(d.tenant)
            app.state.settings.jm_expertise_calibrations[pilot.calibration] = pilot.bundle
            replay = restarted.post(
                d.base + "/expertise/ingest",
                json=pair,
                headers={**d.headers, "Idempotency-Key": key},
            )
    else:
        replay = post(d, pair, key)
    assert replay.status_code == 201 and replay.json() == first.json() and used(d) == 1


def primary(d: Desk) -> tuple[Any, ...]:
    if d.url:
        engine = create_engine(d.url)
        with engine.connect() as c:
            ids = list(
                c.scalars(
                    select(decisions.c.receipt_id)
                    .where(decisions.c.space_id == d.sid)
                    .order_by(decisions.c.scored_at.desc(), decisions.c.receipt_id)
                    .limit(100)
                )
            )
        engine.dispose()
    else:
        ids = [
            str(rid)
            for rid, dec in d.state.decisions.items()
            if str(dec.space_id) == d.sid
        ][-100:]
    views = []
    for route in ("/gate", "/transfer/readiness", "/verify/stats", "/cohorts"):
        r = d.client.get(d.base + route, headers=d.headers)
        assert r.status_code == 200, r.text
        views.append(r.json())
    return ids, *views


def test_primary_window_unchanged_after_101_hints(
    pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = pilot.d
    if d.url:
        d.state.settings.jm_rate_limit_exempt_keys.add(
            d.headers["Authorization"].removeprefix("Bearer ")
        )
    d.final(d.score())
    for _ in range(99):
        d.score()
    before = primary(d)
    assert len(before[0]) == 100
    rows = []
    for _ in range(20):
        subject = d.client.post(
            "/v1/entities",
            headers=d.headers,
            json=dict(space_id=d.sid, entity_type="person", display_name="Subject"),
        )
        assert subject.status_code == 201, subject.text
        rows.extend([{**pilot.row(), "entity_id": subject.json()["id"]}] * 5)
    first = pilot.scan(pilot.body(*rows))
    for i in range(100):
        response = post(d, selection(first, i))
        assert response.status_code == 201, response.text
    extra = selection(pilot.scan())
    assert post(d, extra).status_code == 429
    tomorrow = expertise_scan.server_now() + timedelta(days=1)
    monkeypatch.setattr(expertise_scan, "server_now", lambda: tomorrow)
    monkeypatch.setattr(expertise_ingest, "server_now", lambda: tomorrow)
    receipt = post(d, selection(pilot.scan()))
    assert receipt.status_code == 201 and receipt.json()["verified_primary"] == 1
    assert primary(d) == before and used(d) == 201


def test_normal_score_still_uses_canonical_pipeline(pilot: Pilot) -> None:
    result = post(pilot.d, selection(pilot.scan())).json()
    assert (
        result["origin"] == "hint"
        and result["review_state"] == "pending"
        and result["score"]["tier"] == "SHADOW"
    )
    assert UUID(result["receipt_id"]).version == 5
    ordinary = pilot.d.score()
    assert (
        result["score"]["ranked"] == ordinary["ranked"]
        and result["receipt_id"] != ordinary["receipt_id"]
    )
    pilot.d.final(ordinary)
    assert pilot.d.eligibility()["qualifying_count"] == 1


def test_tenant_erasure_wins_against_late_commit(pilot: Pilot) -> None:
    d = pilot.d
    r = pilot.scan(pilot.body(pilot.row(), pilot.row()))
    key = str(uuid4())
    assert post(d, selection(r), key).status_code == 201
    if d.url:
        store = d.state.store
        asyncio.run(store.purge_tenant(d.tenant))
        assert post(d, selection(r, 1)).status_code in (401, 403, 404, 410)
        engine = create_engine(d.url)
        with engine.connect() as c:
            assert not c.execute(select(expertise_hints)).first()
        engine.dispose()
    else:
        assert (
            d.client.delete("/v1/entities/" + d.eid, headers=d.headers).status_code
            == 204
        )
        assert post(d, selection(r, 1)).status_code == 410
        assert post(d, selection(r), key).status_code == 410


def test_postgres_concurrent_last_space_slot(request: pytest.FixtureRequest) -> None:
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import create_async_engine
    from jm_hosted.db.models import api_keys
    from jm_hosted.storage.postgres import PostgresStore
    from tests.p3_helpers import isolated_app

    url, schema, _ = request.getfixturevalue("security_db")
    engine = create_async_engine(
        url, connect_args={"server_settings": {"search_path": schema}}
    )
    sync = create_engine(
        make_url(url).set(drivername="postgresql+psycopg2"),
        connect_args={"options": "-csearch_path=" + schema},
    )
    try:
        with TestClient(isolated_app(url, PostgresStore(url, engine=engine))) as client:
            tid, headers = tenant(client)
            set_plan(client, tid, "pro")
            state: Any = client.app
            state.state.entity_feature_tenants.add(tid)
            space = client.post(
                "/v1/spaces",
                headers=headers,
                json=dict(
                    name="intake",
                    categories=["claims"],
                    actions=["allow", "hold"],
                    factors=["risk"],
                    oracle_policy="fixture",
                ),
            )
            assert space.status_code == 201, space.text
            sid = space.json()["id"]
            eid = client.post(
                "/v1/entities",
                headers=headers,
                json=dict(entity_type="person", space_id=sid, display_name="Subject"),
            ).json()["id"]
            with sync.begin() as conn:
                key = str(conn.scalar(select(api_keys.c.id).filter_by(tenant_id=tid)))
                conn.execute(
                    expertise_capacity.insert().values(
                        id=str(uuid4()),
                        tenant_id=tid,
                        space_id=sid,
                        day=expertise_ingest.server_now().date(),
                        used=99,
                    )
                )
            d = Desk(client, tid, headers, sid, key, eid, url)
            p = configure_pilot(d)
            r = p.scan(p.body(p.row(), p.row()))
            with ThreadPoolExecutor(max_workers=2) as workers:
                results = list(
                    workers.map(lambda i: post(d, selection(r, i)).status_code, [0, 1])
                )
            assert sorted(results) == [201, 429]
            assert used(d) == 1
    finally:
        sync.dispose()


def test_linked_peer_erasure_retracts_receipt_without_refunding_budget(
    pilot: Pilot,
) -> None:
    from tests.test_entity_links import entity, link

    d = pilot.d
    subject = entity(d.client, d.headers, d.sid, "project")
    peer = entity(d.client, d.headers, d.sid, "system", level=3)
    assert link(d.client, d.headers, subject, peer, "intake").is_success
    mapping = {
        "fields": {
            "reading": [
                {
                    "path": "state.level",
                    "kind": "number",
                    "minimum": 0,
                    "maximum": 10,
                    "linked_entity": {"relationship": "intake", "direction": "out"},
                }
            ]
        },
        "mappings": [
            {
                "category": "claims",
                "entity_type": "project",
                "factors": {"risk": "reading"},
            }
        ],
    }
    assert d.client.put(
        d.base + "/entity-config", headers=d.headers, json=mapping
    ).is_success
    r = pilot.scan(pilot.body({**pilot.row(), "entity_id": subject}))
    assert r["reason_counts"] == {"eligible": 1}
    key = str(uuid4())
    assert post(d, selection(r), key).status_code == 201
    assert d.client.delete("/v1/entities/" + peer, headers=d.headers).status_code == 204
    assert post(d, selection(r), key).status_code == 410
    if d.url:
        engine = create_engine(d.url)
        with engine.connect() as c:
            assert not c.execute(select(expertise_hints)).first()
            assert (
                c.scalar(select(expertise_capacity.c.used).filter_by(bucket=subject))
                == 1
            )
        engine.dispose()
    else:
        assert not any(k[0] == "expertise_hints" for k in d.state.expertise_records)
        assert any(
            v.get("bucket") == subject and v["used"] == 1
            for v in d.state.expertise_records.values()
        )
    assert used(d) == 1


def test_expiry_physically_clears_private_material(
    pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jm_hosted.storage import expertise_retention

    d = pilot.d
    key = str(uuid4())
    r = pilot.scan()
    assert post(d, selection(r), key).status_code == 201
    later = expertise_scan.server_now() + timedelta(days=31)
    monkeypatch.setattr(expertise_retention, "server_now", lambda: later)
    asyncio.run(expertise_retention.sweep(d.state))
    assert not pilot.stored()
    if d.url:
        engine = create_engine(d.url)
        with engine.connect() as c:
            for t in (expertise_hints, expertise_replays, expertise_capacity):
                assert not c.execute(select(t)).first()
        engine.dispose()
    else:
        assert not d.state.expertise_records
    assert post(d, selection(r), key).status_code == 404 and used(d) == 1
