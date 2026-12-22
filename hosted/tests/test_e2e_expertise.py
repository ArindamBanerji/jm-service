"""Qualify real scan, admission and erasure paths on isolated durable tenants."""

import json
import os
from dataclasses import replace
from typing import Any
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, func, select

from jm_hosted.db import models as db
from jm_hosted.billing.tiers import TIERS
from tests.test_async_scan import engine_call, finished
from tests.test_brain_engine import (
    build_pilot,
    postgres_pilot as postgres_pilot,
    queued_pilot as queued_pilot,
    submit,
)
from tests.test_security import security_db as security_db
from tests.test_expertise_ingest import post, primary, selection
from tests.test_expertise_review import body, hints, verify
from tests.test_expertise_scan import Pilot
from tests.test_extractor_registry import Registry, registry as registry
from tests.test_replay_fix import historical
from tests.test_webhook_adapter import RESULT, response, transport


@pytest.fixture
def pilot(request: pytest.FixtureRequest) -> Pilot:
    # PostgreSQL uses the repository's guarded disposable-schema fixture.
    name = "postgres_pilot" if os.getenv("JM_TEST_POSTGRES_URL") else "queued_pilot"
    selected: Pilot = request.getfixturevalue(name)
    return selected


def preview(p: Pilot, source: dict[str, Any]) -> dict[str, Any]:
    engine_call(p, "stop")
    pending = submit(p, source)
    assert pending.status_code == 202 and pending.json()["status"] == "queued"
    engine_call(p, "start")
    result = finished(p, pending.json()["scan_id"])
    assert result["status"] == "done" and result["ingested"] == 0
    return result


def test_e2e_deterministic_scan_to_graduation(
    pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = pilot.d
    registered = d.client.get(d.base + "/extractors", headers=d.headers)
    assert registered.is_success and any(
        r["name"] == "deterministic" for r in registered.json()
    )
    enrolled = d.client.post(
        "/v1/entities",
        headers=d.headers,
        json={"entity_type": "person", "space_id": d.sid, "display_name": "Control"},
    )
    assert enrolled.status_code == 201
    control = replace(d, eid=enrolled.json()["id"])
    for _ in range(5):
        control.final(control.score())
    assert control.eligibility()["graduated"]
    monkeypatch.setitem(TIERS, "free", TIERS["pro"])
    config = d.client.get("/v1/spaces", headers=d.headers).json()["items"][0]["config"]
    recipient = d.client.post(
        "/v1/spaces", headers=d.headers, json={**config, "name": "Recipient"}
    )
    assert recipient.status_code == 201

    def transfer() -> dict[str, Any]:
        result = d.client.get(
            d.base + "/transfer/preview",
            params={"target": recipient.json()["id"]},
            headers=d.headers,
        )
        assert result.is_success
        return dict(result.json())

    rankings = [subject.score()["ranked"] for subject in (d, control)]
    donor_before = transfer()
    before = primary(d)
    source = pilot.body()
    source["input"] = {
        "kind": "text",
        "entity_id": d.eid,
        "category": "claims",
        "text": "risk=30%",
    }
    report = preview(pilot, source)
    candidates = [item for item in report["items"] if item["actionable"]]
    best = min(candidates, key=lambda item: item["distance"])
    assert best["factors"] == {"risk": 0.3}
    pair = {"scan_id": report["scan_id"], "candidate_id": best["candidate_id"]}
    key = str(uuid4())
    issue = post(d, pair, key)
    assert issue.status_code == 201
    hint = issue.json()
    reviewed = verify(d, body(hint))
    assert reviewed.is_success and reviewed.json()["verdict"] == "CONFIRM"
    assert reviewed.json()["learned"] is False
    assert primary(d) == before and transfer() == donor_before
    assert [subject.score()["ranked"] for subject in (d, control)] == rankings
    for _ in range(5):
        d.final(d.score())
    assert d.eligibility()["graduated"] and not hints(d, "reviewed")
    after = primary(d)
    historical(post(d, pair, key), hint, "graduated")
    assert primary(d) == after


def test_e2e_cross_tenant_isolation(
    pilot: Pilot, registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = pilot.d
    assert a.url and a.client.portal
    other = build_pilot(a.client, a.url)
    b = other.d
    assert b.tenant != a.tenant
    policy_path = b.base + "/expertise/policy"
    policy = b.client.get(policy_path, headers=b.headers).json()
    assert b.client.put(
        policy_path, headers=b.headers, json={**policy, "external_extraction": True}
    ).is_success
    second = Registry(
        b, {**registry.cfg, "credential_ref": str(uuid4()), "source_refs": [other.ref]}
    )
    for p, reg, token in ((pilot, registry, "fixture-A"), (other, second, "fixture-B")):
        info = reg.register()
        reg.provision(token=token)
        p.bundle.update(
            extractor="remote",
            registration_id=info["registration_id"],
            registration_revision=2,
            provider_region="us",
            provider_retention_days=0,
        )

    expected_token = "fixture-A"

    def deliver(req: httpx.Request) -> httpx.Response:
        assert req.headers["Authorization"] == "Bearer " + expected_token
        return response(json.dumps(RESULT).encode())

    transport(monkeypatch, deliver)
    report = preview(pilot, {**pilot.body(), "extractor": "remote"})
    issued = post(a, selection(report))
    assert (
        issued.status_code == 201
        and hints(a)[0]["receipt_id"] == issued.json()["receipt_id"]
    )
    for suffix in (
        "/expertise/scans/" + report["scan_id"],
        "/expertise/scans/" + report["scan_id"] + "/status",
        "/extractors/remote/health",
    ):
        assert a.client.get(a.base + suffix, headers=b.headers).status_code in (
            403,
            404,
        )
    assert (
        b.client.get(
            b.base + "/expertise/scans/" + report["scan_id"], headers=b.headers
        ).status_code
        == 404
    )
    assert post(b, selection(report)).status_code == 404 and not hints(b)
    engine = create_engine(a.url)
    tables = (
        db.expertise_scans,
        db.expertise_hints,
        db.expertise_replays,
        db.brain_jobs,
        db.brain_scan_keys,
        db.brain_sources,
        db.extractor_registrations,
        db.extractor_credentials,
        db.brain_scan_budget,
    )

    def counts(tenant: str) -> list[int]:
        with engine.connect() as conn:
            return [
                int(
                    conn.execute(
                        select(func.count())
                        .select_from(t)
                        .where(t.c.tenant_id == tenant)
                    ).scalar_one()
                )
                for t in tables
            ]

    try:
        before_b = counts(b.tenant)
        assert before_b == [0, 0, 0, 0, 0, 0, 1, 1, 0]
        with engine.connect() as conn:
            assert (
                conn.execute(
                    select(db.brain_scan_budget.c.used).filter_by(tenant_id=a.tenant)
                ).scalar_one()
                == 1
            )
        a.client.portal.call(a.state.store.delete, a.tenant)
        assert counts(a.tenant) == [0] * len(tables)
        assert counts(b.tenant) == before_b and b.eligibility()["is_cold"]
        with engine.connect() as conn:
            assert conn.scalar(select(db.tenants.c.id).filter_by(id=a.tenant)) is None
            for table in db.metadata.tables.values():
                if "tenant_id" in table.c:
                    assert (
                        conn.scalar(
                            select(func.count())
                            .select_from(table)
                            .where(table.c.tenant_id == a.tenant)
                        )
                        == 0
                    ), table.name
        expected_token = "fixture-B"
        assert (
            preview(other, {**other.body(), "extractor": "remote"})["eligible_segments"]
            == 1
        )
    finally:
        engine.dispose()
