"""Hint outcomes stay isolated in memory and across durable restarts."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import create_engine, select, update

from jm_hosted.db.models import expertise_reviews, spaces
from jm_hosted.main import create_app
from jm_hosted.scoring.oracle import TrustedEvidence
from jm_hosted.timing import normalize_timestamp, server_now
from tests.test_evidence_policy import _attested, _register_key
from tests.test_expertise_policy import Desk, expertise_desk as expertise_desk
from tests.test_expertise_scan import Pilot, expertise_pilot as expertise_pilot
from tests.test_expertise_ingest import post, selection, primary


def issue(p: Pilot) -> dict[str, Any]:
    r = post(p.d, selection(p.scan()))
    assert r.status_code == 201, r.text
    return dict(r.json())


def body(h: dict[str, Any]) -> dict[str, Any]:
    return dict(
        receipt_id=h["receipt_id"],
        executed_action=h["score"]["action"],
        observed_at=server_now().isoformat(),
        evidence_id="outcome-one",
    )


def verify(
    d: Desk, b: dict[str, Any], headers: dict[str, str] | None = None
) -> Response:
    return d.client.post(
        d.base + "/verify", headers=d.headers if headers is None else headers, json=b
    )


def hints(d: Desk, state: str = "pending") -> list[dict[str, Any]]:
    r = d.client.get(
        d.base + "/expertise/hints", headers=d.headers, params={"state": state}
    )
    assert r.status_code == 200, r.text
    return list(r.json()["items"])


def test_verify_hint_requires_verifier_or_owner(pilot: Pilot) -> None:
    d = pilot.d
    b = body(issue(pilot))
    assert verify(d, b, {}).status_code == 401
    if d.url:

        def key(role: str) -> dict[str, str]:
            res = d.client.post(
                f"/v1/tenants/{d.tenant}/keys", headers=d.headers, json={"role": role}
            )
            return {"Authorization": "Bearer " + res.json()["api_key"]}

        assert verify(d, b, key("scorer")).status_code == 403
        verifier = key("verifier")
        assert d.client.get(d.base + "/expertise/hints", headers=verifier).is_success
        assert verify(d, b, verifier).is_success
    else:
        assert verify(d, b).is_success


def test_hint_without_outcome_stays_pending(pilot: Pilot) -> None:
    d, b = pilot.d, body(issue(pilot))
    rid = UUID(b["receipt_id"])
    d.state.evidence[d.tenant, rid, b["evidence_id"]] = TrustedEvidence(
        d.tenant,
        rid,
        str(rid),
        b["evidence_id"],
        normalize_timestamp(b["observed_at"]),
        "pending",
    )
    r = verify(d, b)
    assert r.json()["verdict"] == "NO_LABEL" and not r.json()["learned"]
    assert hints(d)[0]["receipt_id"] == str(rid) and hints(d, "reviewed") == []
    assert (
        verify(d, {**b, "evidence_id": "independent-outcome"}).json()["verdict"]
        == "CONFIRM"
    )


def test_signed_evidence_policy_is_preserved(
    pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, b = pilot.d, body(issue(pilot))
    if d.url:
        engine = create_engine(d.url)
        with engine.begin() as cx:
            cx.execute(
                update(spaces)
                .filter_by(id=d.sid)
                .values(evidence_policy="attested_only")
            )
        engine.dispose()
    else:
        d.state.spaces[d.tenant, UUID(d.sid)].evidence_policy = "attested_only"
    assert verify(d, b).status_code == 422
    key = _register_key(monkeypatch, d.tenant)
    assert verify(d, _attested(b, d.tenant, d.sid, "other", key)).status_code == 422
    assert (
        verify(d, _attested(b, d.tenant, d.sid, b["receipt_id"], key)).json()[
            "evidence_source"
        ]
        == "attested"
    )


def test_competing_final_outcomes_cannot_both_commit(pilot: Pilot) -> None:
    d, b = pilot.d, body(issue(pilot))
    other = {**b, "executed_action": "hold", "evidence_id": "outcome-two"}
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda v: verify(d, v), (b, other)))
    assert sorted(r.status_code for r in replies) == [200, 409]
    i = next(i for i, r in enumerate(replies) if r.is_success)
    assert verify(d, (b, other)[i]).json() == replies[i].json()


def test_closed_gate_allows_review_without_learning(pilot: Pilot) -> None:
    d, b = pilot.d, body(issue(pilot))
    gate = d.client.get(d.base + "/gate", headers=d.headers).json()["categories"][0]
    r = verify(d, b).json()
    assert gate["status"] == "CLOSED" and r["gate"] == gate and not r["learned"]
    assert (
        not r["propagated_to"]
        and not hints(d)
        and hints(d, "reviewed")[0]["advisory_weight"] == 1
    )


def test_hint_has_no_primary_side_effects(
    pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jm_hosted.billing.tiers import TIERS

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
    for _ in range(5):
        control.final(control.score())
    assert control.eligibility()["graduated"]
    config = d.client.get("/v1/spaces", headers=d.headers).json()["items"][0]["config"]
    recipient = d.client.post(
        "/v1/spaces", headers=d.headers, json={**config, "name": "Recipient"}
    )
    assert recipient.status_code == 201, recipient.text
    transfer_path = "/transfer/preview?target=" + recipient.json()["id"]
    before_ranks = [subject.score()["ranked"] for subject in (d, control)]

    def snapshot() -> tuple[Any, ...]:
        extra = []
        for path in (
            transfer_path,
            "/scorer/diagnostics",
            "/verify/queue",
            "/chain/history",
            "/feedback/history",
        ):
            res = d.client.get(d.base + path, headers=d.headers)
            assert res.is_success, res.text
            extra.append(res.json())
        return (*primary(d), *extra)

    before = snapshot()
    assert verify(d, body(issue(pilot))).is_success
    assert snapshot() == before and d.eligibility()["qualifying_count"] == 0
    assert [subject.score()["ranked"] for subject in (d, control)] == before_ranks


def test_hint_cannot_train_via_feedback(pilot: Pilot) -> None:
    d, b = pilot.d, body(issue(pilot))
    for path, data in (
        ("/feedback", {"correct_action": "hold"}),
        ("/feedback/implicit", {"signal_type": "accepted"}),
    ):
        r = d.client.post(
            d.base + path,
            headers=d.headers,
            json={"receipt_id": b["receipt_id"], **data},
        )
        assert r.status_code == 404
    assert hints(d)[0]["review_state"] == "pending"


def test_ordinary_verify_still_learns_when_eligible(pilot: Pilot) -> None:
    d = pilot.d
    assert verify(d, body(issue(pilot))).is_success
    if d.url:
        d.state.settings.jm_rate_limit_exempt_keys.add(d.headers["Authorization"][7:])
    learned = False
    for i in range(25):
        issued = d.client.post(
            d.base + "/score",
            headers={**d.headers, "Idempotency-Key": str(uuid4())},
            json={
                "reference": {"reference_id": "case"},
                "category": "claims",
                "factors": {"risk": 0.3},
            },
        )
        assert issued.status_code == 201
        receipt = issued.json()
        r = verify(
            d,
            {
                **body({"receipt_id": receipt["receipt_id"], "score": receipt}),
                "evidence_id": f"primary-{i}",
            },
        )
        assert r.is_success, r.text
        learned |= r.json()["learned"]
    assert learned and d.eligibility()["qualifying_count"] == 0


def test_weight_reaches_zero_at_threshold(pilot: Pilot) -> None:
    d = pilot.d
    assert verify(d, body(issue(pilot))).is_success
    for i in range(1, 6):
        d.final(d.score())
        items = hints(d, "reviewed")
        if i < 5:
            assert items[0]["advisory_weight"] == pytest.approx(1 - i / 5)
        else:
            assert not items and d.eligibility()["graduated"]


def test_primary_verification_racing_ingest_serializes(pilot: Pilot) -> None:
    d = pilot.d
    for _ in range(4):
        d.final(d.score())
    pair, last = selection(pilot.scan()), d.score()
    with ThreadPoolExecutor(2) as pool:
        issuance = pool.submit(post, d, pair)
        final = pool.submit(d.final, last)
        assert issuance.result().status_code in (201, 409)
        final.result()
    assert d.eligibility()["graduated"] and not hints(d)


def test_graduation_suppresses_late_review(pilot: Pilot) -> None:
    d, b = pilot.d, body(issue(pilot))
    for _ in range(5):
        d.final(d.score())
    reply = verify(d, b)
    assert not hints(d) and reply.status_code == 200
    assert reply.json()["verdict"] == "NO_LABEL" and not reply.json()["learned"]


def test_stale_hint_hidden_after_remap(pilot: Pilot) -> None:
    d, b = pilot.d, body(issue(pilot))
    assert d.client.patch(
        "/v1/entities/" + d.eid, headers=d.headers, json={"state": {"value": 0.7}}
    ).is_success
    mapping = dict(
        fields={"v": [dict(path="state.value", kind="number", minimum=0, maximum=1)]},
        mappings=[dict(entity_type="person", category="claims", factors={"risk": "v"})],
    )
    assert d.client.put(
        d.base + "/entity-config", headers=d.headers, json=mapping
    ).is_success
    assert not hints(d) and verify(d, b).status_code == 409


@pytest.mark.parametrize("erase", ["entity", "source"])
def test_erasure_removes_advisory_material(pilot: Pilot, erase: str) -> None:
    d, b = pilot.d, body(issue(pilot))
    assert verify(d, b).is_success
    if erase == "entity":
        assert d.client.delete("/v1/entities/" + d.eid, headers=d.headers).is_success
    else:
        policy = d.client.get(d.base + "/expertise/policy", headers=d.headers).json()
        assert d.client.put(
            d.base + "/expertise/policy",
            headers=d.headers,
            json={**policy, "source_refs": []},
        ).is_success
    assert not hints(d, "reviewed") and verify(d, b).status_code == 404
    if d.url:
        engine = create_engine(d.url)
        with engine.connect() as cx:
            assert not cx.execute(select(expertise_reviews)).first()
        engine.dispose()
    else:
        assert all(k[0] != "expertise_reviews" for k in d.state.expertise_records)


def test_startup_ignores_deleted_hint_scopes(pilot: Pilot) -> None:
    d, b = pilot.d, body(issue(pilot))
    reviewed = verify(d, b).json()
    assert not reviewed["learned"]
    if d.url:
        with TestClient(create_app()) as restarted:
            app: Any = restarted.app
            app.state.entity_feature_tenants.add(d.tenant)
            app.state.settings.jm_expertise_calibrations[pilot.calibration] = (
                pilot.bundle
            )
            restored = replace(d, client=restarted)
            assert verify(restored, b).json() == reviewed
            assert hints(restored, "reviewed")[0]["receipt_id"] == b["receipt_id"]
    assert d.client.delete(d.base, headers=d.headers).is_success
    if d.url:
        with TestClient(create_app()) as restarted:
            assert restarted.get(d.base + "/gate", headers=d.headers).status_code == 404
    assert b["receipt_id"] not in {str(r) for r in d.state.finals}


def test_hint_pages_scope_cursor_and_filter_review_state(pilot: Pilot) -> None:
    d = pilot.d
    report = pilot.scan(pilot.body(pilot.row(), pilot.row(), pilot.row()))
    receipts = [post(d, selection(report, i)).json() for i in range(3)]
    assert verify(d, body(receipts[0])).is_success
    first = d.client.get(d.base + "/expertise/hints?limit=1", headers=d.headers).json()
    assert len(first["items"]) == 1 and first["next_cursor"]
    second = d.client.get(
        d.base + "/expertise/hints",
        headers=d.headers,
        params={"cursor": first["next_cursor"], "limit": 1},
    ).json()
    assert {first["items"][0]["receipt_id"], second["items"][0]["receipt_id"]} == {
        r["receipt_id"] for r in receipts[1:]
    }
    assert second["next_cursor"] is None
    assert (
        d.client.get(
            d.base + "/expertise/hints",
            headers=d.headers,
            params={"cursor": first["next_cursor"], "state": "reviewed"},
        ).status_code
        == 400
    )
    assert hints(d, "reviewed")[0]["proximity_score"] > 0


def test_hint_observation_precedes_issuance(pilot: Pilot) -> None:
    from datetime import timedelta

    d, b = pilot.d, body(issue(pilot))
    b["observed_at"] = (server_now() - timedelta(minutes=2)).isoformat()
    assert verify(d, b).status_code == 422 and hints(d)[0]["review_state"] == "pending"
