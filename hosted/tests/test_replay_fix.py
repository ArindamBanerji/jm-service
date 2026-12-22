"""Exercise live delivery, stale history and primary isolation on both intake stores."""

from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx2 import Response
from sqlalchemy import Table, create_engine, select, update

from jm_hosted.billing.tiers import TIERS
from jm_hosted.db.models import (
    expertise_capacity,
    expertise_hints,
    expertise_replays,
    expertise_reviews,
    spaces,
)
from tests.test_expertise_ingest import post, primary, selection, used
from tests.test_expertise_policy import Desk, expertise_desk as expertise_desk
from tests.test_expertise_review import body, verify
from tests.test_expertise_scan import Pilot, expertise_pilot as expertise_pilot


def issued(p: Pilot) -> tuple[dict[str, str], str, dict[str, Any]]:
    pair, key = selection(p.scan()), str(uuid4())
    r = post(p.d, pair, key)
    assert r.status_code == 201, r.text
    return pair, key, dict(r.json())


def graduate(d: Desk) -> None:
    for _ in range(5):
        d.final(d.score())
    assert d.eligibility()["graduated"]


def rows(d: Desk, table: Table) -> list[dict[str, Any]]:
    if d.url:
        engine = create_engine(d.url)
        try:
            with engine.connect() as cx:
                query = select(table).filter_by(space_id=d.sid, tenant_id=d.tenant)
                return [dict(row) for row in cx.execute(query).mappings()]
        finally:
            engine.dispose()
    return [
        dict(row)
        for (name, _), row in d.state.expertise_records.items()
        if name == table.name
        and row["space_id"] == d.sid
        and row["tenant_id"] == d.tenant
    ]


def intake_state(d: Desk) -> tuple[Any, ...]:
    return (
        used(d),
        len(rows(d, expertise_hints)),
        len(rows(d, expertise_replays)),
        sorted((r["bucket"], r["used"]) for r in rows(d, expertise_capacity)),
    )


def historical(response: Response, receipt: dict[str, Any], reason: str) -> None:
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {
        "reason": reason,
        "receipt_id": receipt["receipt_id"],
        "actionable": False,
        "historical": True,
        "historical_recommendation": receipt["score"]["action"],
    }


def test_replay_after_graduation_returns_stale(pilot: Pilot) -> None:
    pair, key, receipt = issued(pilot)
    graduate(pilot.d)
    before = intake_state(pilot.d)
    historical(post(pilot.d, pair, key), receipt, "graduated")
    assert intake_state(pilot.d) == before


def test_replay_different_key_after_graduation(pilot: Pilot) -> None:
    _, _, receipt = issued(pilot)
    graduate(pilot.d)
    before = intake_state(pilot.d)
    fresh = pilot.scan()
    assert not fresh["items"][0]["actionable"]
    historical(post(pilot.d, selection(fresh)), receipt, "graduated")
    assert intake_state(pilot.d) == before


def test_replay_after_calibration_change(pilot: Pilot) -> None:
    pair, key, receipt = issued(pilot)
    before = intake_state(pilot.d)
    pilot.bundle["version"] = "new-calibration"
    historical(post(pilot.d, pair, key), receipt, "calibration_stale")
    historical(post(pilot.d, selection(pilot.scan())), receipt, "calibration_stale")
    pilot.bundle["version"] = "fixture-approved"
    pilot.bundle["radius"]["claims"] += 1
    historical(post(pilot.d, pair, key), receipt, "calibration_stale")
    del pilot.d.state.settings.jm_expertise_calibrations[pilot.calibration]
    historical(post(pilot.d, pair, key), receipt, "calibration_stale")
    assert intake_state(pilot.d) == before


def test_replay_after_schema_change(pilot: Pilot) -> None:
    d = pilot.d
    pair, key, receipt = issued(pilot)
    before = intake_state(d)
    mapping = dict(
        fields={"v": [dict(path="state.value", kind="number", minimum=0, maximum=1)]},
        mappings=[dict(entity_type="person", category="claims", factors={"risk": "v"})],
    )
    assert d.client.put(
        d.base + "/entity-config", headers=d.headers, json=mapping
    ).is_success
    historical(post(d, pair), receipt, "schema_changed")
    if d.url:
        engine = create_engine(d.url)
        try:
            with engine.begin() as cx:
                config = dict(
                    cx.execute(select(spaces.c.config).filter_by(id=d.sid)).scalar_one()
                )
                config["factors"] = [*config["factors"], "urgency"]
                cx.execute(update(spaces).filter_by(id=d.sid).values(config=config))
        finally:
            engine.dispose()
    else:
        d.state.spaces[d.tenant, UUID(d.sid)].config.factors.append("urgency")
    historical(post(d, pair, key), receipt, "schema_changed")
    assert intake_state(d) == before


def test_valid_replay_is_idempotent(pilot: Pilot) -> None:
    pair, key, receipt = issued(pilot)
    before = intake_state(pilot.d)
    assert post(pilot.d, pair, key).json() == receipt
    assert intake_state(pilot.d) == before
    new_pair, alias = selection(pilot.scan()), str(uuid4())
    assert post(pilot.d, new_pair, alias).json() == receipt
    assert post(pilot.d, new_pair, alias).json() == receipt
    assert intake_state(pilot.d) == (before[0], before[1], before[2] + 1, before[3])


def test_verify_hint_after_graduation_returns_learned_false(pilot: Pilot) -> None:
    d = pilot.d
    _, _, receipt = issued(pilot)
    graduate(d)
    before = primary(d)
    result = verify(d, body(receipt))
    assert result.is_success, result.text
    assert result.json()["verdict"] == "NO_LABEL" and result.json()["learned"] is False
    assert result.json()["resolved_action"] is None
    assert primary(d) == before and not rows(d, expertise_reviews)


def test_scan_candidates_hide_graduated_entities(pilot: Pilot) -> None:
    d, key = pilot.d, str(uuid4())
    original = pilot.send(pilot.body(), key).json()
    assert original["items"][0]["actionable"]
    graduate(d)
    page = d.client.get(
        d.base + "/expertise/scans/" + original["scan_id"], headers=d.headers
    )
    for retained in (page.json(), pilot.send(pilot.body(), key).json()):
        row = retained["items"][0]
        assert retained["eligible_segments"] == 1  # Frozen scan-time count.
        assert (
            not row["actionable"]
            and row["reason"] == "graduated"
            and row["distance"] is None
        )
    fresh = pilot.scan()
    assert fresh["eligible_segments"] == 0
    assert (
        fresh["items"][0]["reason"] == "established_entity"
        and not fresh["items"][0]["actionable"]
    )


def test_primary_isolation_preserved_after_replay_fix(
    pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(TIERS, "free", TIERS["pro"])
    d = pilot.d
    control = replace(
        d,
        eid=d.client.post(
            "/v1/entities",
            headers=d.headers,
            json=dict(space_id=d.sid, entity_type="person", display_name="Control"),
        ).json()["id"],
    )
    config = d.client.get("/v1/spaces", headers=d.headers).json()["items"][0]["config"]
    recipient = d.client.post(
        "/v1/spaces", headers=d.headers, json={**config, "name": "Recipient"}
    )
    assert recipient.status_code == 201
    path = d.base + "/transfer/preview?target=" + recipient.json()["id"]

    def snapshot() -> tuple[Any, ...]:
        preview = d.client.get(path, headers=d.headers)
        assert preview.is_success, preview.text
        return (*primary(d), preview.json())

    ordinary = control.score()
    before = snapshot()
    pair, key, receipt = issued(pilot)
    assert verify(d, body(receipt)).is_success
    assert post(d, pair, key).json() == receipt
    assert snapshot() == before
    control.final(ordinary)
    assert (
        control.eligibility()["qualifying_count"] == 1
        and d.eligibility()["qualifying_count"] == 0
    )
    assert control.score()["ranked"] == ordinary["ranked"]
