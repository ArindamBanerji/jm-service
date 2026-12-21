"""External v3.6 API acceptance checks. Run this module serially with dedicated tenant keys."""

from __future__ import annotations
from collections.abc import Iterator
from contextlib import contextmanager
import re
from uuid import UUID
import httpx
import pytest
from tests.external.jm_external import BASE, RUN, Data, JM, other, secret


@pytest.fixture(scope="module")
def tenants() -> Iterator[dict[str, JM]]:
    clients = {str(n): JM(secret(f"JM_TEST_KEY_{n}"), f"KEY_{n}") for n in range(1, 5)}
    try:
        yield clients
    finally:
        for name, client in clients.items():
            try:
                rows = client.call("GET", "v1/spaces")
                assert rows["items"] == [], f"{client.label}: leftover spaces"
            finally:
                client.http.close()


def fresh(clients: dict[str, JM], label: str) -> JM:
    if label not in clients:
        row = clients["1"].call(
            "POST",
            "register",
            {"email": f"jm-v36-{RUN}-{label.lower()}@example.test"},
            201,
        )
        clients[label] = JM(row["api_key"], "registered-" + label)
    return clients[label]


@pytest.fixture
def jm(tenants: dict[str, JM]) -> JM:
    return tenants["1"]


@pytest.fixture
def space(jm: JM) -> Iterator[str]:
    with jm.space() as sid:
        yield sid


@contextmanager
def pair(jm: JM) -> Iterator[tuple[str, str]]:
    with jm.space(effective_until="2027-01-01") as a, jm.space(
        effective_from="2027-01-01"
    ) as b:
        yield a, b


def train_feedback(jm: JM, sid: str) -> Data:
    assert jm.earn(sid)["gate"]["status"] == "OPEN"
    return jm.score(sid)


def confirm_chain(jm: JM, a: str, b: str) -> Data:
    jm.earn(a)
    jm.link(a, b)
    score = jm.score(a, 0.81, ref="handoff")
    jm.verify(a, score)
    return score


def apply(jm: JM, a: str, b: str) -> Data:
    result: Data = jm.call(
        "POST", f"v1/spaces/{b}/transfer/apply", {"donor_space_id": a}
    )
    return result


def cohort_sample(jm: JM, sid: str) -> tuple[str, list[Data]]:
    agent = str(UUID(int=41))
    scores = [jm.score(sid, agent=agent) for _ in range(10)]
    for i, score in enumerate(scores[:8]):
        jm.verify(sid, score, i < 6)
    return agent, scores


def assert_change(jm: JM, sid: str) -> None:
    before = train_feedback(jm, sid)
    target = other(before["action"])
    for _ in range(4):
        assert jm.correct(sid, jm.score(sid), action=target)["applied"]
    after = jm.score(sid)

    def probability(row: Data) -> float:
        return float(
            next(r["probability"] for r in row["ranked"] if r["action"] == target)
        )

    assert probability(after) > probability(before)


def test_A01_health(jm: JM) -> None:
    assert jm.call("GET", "health")["status"] == "ok"


def test_A02_registration(tenants: dict[str, JM]) -> None:
    created = fresh(tenants, "registration")
    assert created.call("GET", "v1/usage")["plan"] == "free"


def test_A03_create_space(jm: JM, space: str) -> None:
    row = next(r for r in jm.call("GET", "v1/spaces")["items"] if r["id"] == space)
    assert (
        row["config"]["categories"] == ["routine", "urgent"]
        and row["config"]["actions"] == ["accept", "hold"]
        and row["config"]["factors"] == ["risk"]
    )


def test_A04_score(jm: JM, space: str) -> None:
    row = jm.score(space)
    assert (
        UUID(row["receipt_id"])
        and row["action"] in ("accept", "hold")
        and row["tier"] == "SHADOW"
    )


def test_A05_uncertainty(jm: JM, space: str) -> None:
    value = jm.score(space)["uncertainty_score"]
    assert isinstance(value, float) and 0 <= value <= 1


def test_A06_confirm(jm: JM, space: str) -> None:
    assert jm.verify(space, jm.score(space))["verdict"] == "CONFIRM"


def test_A07_override(jm: JM, space: str) -> None:
    assert jm.verify(space, jm.score(space), False)["verdict"] == "OVERRIDE"


def test_A08_closed(jm: JM, space: str) -> None:
    jm.verify(space, jm.score(space))
    assert jm.gate(space)["verified"] == 1 and jm.gate(space)["status"] == "CLOSED"


def test_A09_twenty(jm: JM, space: str) -> None:
    last = jm.earn(space)
    assert last["gate"]["status"] == "OPEN" and last["gate"]["verified"] == 20


def test_A10_gate_open(jm: JM, space: str) -> None:
    jm.earn(space)
    gate = jm.gate(space)
    assert gate["status"] == "OPEN" and gate["signal"] >= gate["theta"]


def test_A11_usage_delta(jm: JM, space: str) -> None:
    before = jm.call("GET", "v1/usage")["scored"]
    jm.score(space)
    assert jm.call("GET", "v1/usage")["scored"] == before + 1


def test_A12_webhook_crud(jm: JM, space: str) -> None:
    path = f"v1/spaces/{space}/webhooks"
    hook = jm.call(
        "POST",
        path,
        {"url": "https://example.com/jm-v36-hook", "events": ["CONFIRM"]},
        201,
        unavailable=(403, "Full analytics requires an eligible plan"),
    )["id"]
    try:
        assert hook in [r["id"] for r in jm.call("GET", path)["items"]]
    finally:
        jm.call("DELETE", path + "/" + hook)
    assert not any(
        r["id"] == hook and r["active"] for r in jm.call("GET", path)["items"]
    )


def test_A13_importance(jm: JM, space: str) -> None:
    entity = jm.call(
        "POST",
        "v1/entities",
        dict(entity_type="system", display_name="QA desk", space_id=space),
        201,
        unavailable=(404, "Entity features are not enabled"),
    )
    eid = entity.get("entity_id") or entity["id"]
    result = jm.read(space, f"importance/{eid}?category=routine")
    assert result["category"] == "routine"


def test_A14_qualification(jm: JM, space: str) -> None:
    assert "metrics" in jm.read(space, "qualification")


def test_A15_feature_discovery(jm: JM) -> None:
    paths = jm.call("GET", "openapi.json")["paths"]
    for tail in (
        "/cohorts",
        "/chain",
        "/transfer/readiness",
        "/verify/queue",
        "/scorer/diagnostics",
    ):
        assert any(p.endswith(tail) for p in paths)


def test_A16_pricing(jm: JM) -> None:
    assert "Free" in [p["name"] for p in jm.call("GET", "pricing/api")["tiers"]]


def test_A17_invalid_factors(jm: JM, space: str) -> None:
    jm.call(
        "POST",
        f"v1/spaces/{space}/score",
        dict(
            reference={"reference_id": "bad"}, category="routine", factors={"risk": 2}
        ),
        422,
    )


def test_A18_missing_space(jm: JM) -> None:
    jm.call(
        "POST",
        f"v1/spaces/{UUID(int=0)}/score",
        dict(
            reference={"reference_id": "missing"},
            category="routine",
            factors={"risk": 0.5},
        ),
        404,
    )


def test_A19_unauthenticated() -> None:
    assert httpx.get(BASE + "/v1/spaces", timeout=60).status_code == 401


def test_A20_rate_limit() -> None:
    with httpx.Client(
        base_url=BASE + "/",
        timeout=60,
        headers={"Authorization": "Bearer " + secret("JM_DEMO_KEY")},
    ) as client:
        for _ in range(121):
            response = client.get("v1/usage")
            if response.status_code == 429:
                body = response.json()
                assert body["error"] == "rate_limited" and body["retry_after"] > 0
                return
            assert response.status_code == 200
        pytest.fail("No per-minute 429 during bounded sequential free-tier usage reads")


def test_B01_correction(jm: JM, space: str) -> None:
    assert jm.correct(space, train_feedback(jm, space))["applied"]


def test_B02_closed_queue(jm: JM, space: str) -> None:
    assert not jm.correct(space, jm.score(space))["applied"]
    assert jm.gate(space)["status"] == "CLOSED"


def test_B03_stats(jm: JM, space: str) -> None:
    jm.correct(space, train_feedback(jm, space))
    stats = jm.read(space, "feedback/stats")
    assert (
        stats["total_events"]
        == stats["explicit_count"]
        == stats["preference_updates_applied"]
        == 1
    )


def test_B04_history(jm: JM, space: str) -> None:
    row = jm.score(space)
    jm.correct(space, row)
    assert (
        jm.read(space, "feedback/history")["items"][0]["receipt_id"]
        == row["receipt_id"]
    )


def test_B05_duplicate(jm: JM, space: str) -> None:
    row = jm.score(space)
    jm.correct(space, row)
    jm.correct(space, row, 409)


def test_B06_invalid_action(jm: JM, space: str) -> None:
    jm.correct(space, jm.score(space), 422, "unknown")


def test_B07_probability_shift(jm: JM, space: str) -> None:
    assert_change(jm, space)


def test_B08_gate_after_feedback(jm: JM, space: str) -> None:
    score = train_feedback(jm, space)
    prior = jm.gate(space)
    assert jm.correct(space, score)["applied"]
    after = jm.gate(space)
    assert (
        after["status"] == prior["status"] == "OPEN"
        and after["verified"] == prior["verified"]
    )


def test_B09_queue_order(jm: JM, space: str) -> None:
    rows = [jm.score(space, x) for x in (0.1, 0.5, 0.8)]
    queue = jm.read(space, "verify/queue")
    assert {r["receipt_id"] for r in rows} == {r["receipt_id"] for r in queue}
    assert [r["uncertainty_score"] for r in queue] == sorted(
        [r["uncertainty_score"] for r in rows], reverse=True
    )


def test_B10_queue_verified(jm: JM, space: str) -> None:
    done = jm.score(space)
    pending = jm.score(space)
    jm.verify(space, done)
    assert [r["receipt_id"] for r in jm.read(space, "verify/queue")] == [
        pending["receipt_id"]
    ]


def test_B11_queue_category(jm: JM, space: str) -> None:
    jm.score(space)
    row = jm.score(space, category="urgent")
    assert [
        r["receipt_id"] for r in jm.read(space, "verify/queue?category=urgent")
    ] == [row["receipt_id"]]


def test_B12_queue_limit(jm: JM, space: str) -> None:
    for _ in range(4):
        jm.score(space)
    assert len(jm.read(space, "verify/queue?limit=2")) == 2


def test_B13_correction_ratio(jm: JM, space: str) -> None:
    for x, ok in (
        (0.50, False),
        (0.48, False),
        (0.01, False),
        (0.02, True),
        (0.03, True),
        (0.04, True),
        (0.05, True),
        (0.06, True),
    ):
        jm.verify(space, jm.score(space, x), ok)
    st = jm.read(space, "verify/stats")
    expected = (
        st["high_uncertainty_corrections"] / st["high_uncertainty_verified"]
    ) / (st["low_uncertainty_corrections"] / st["low_uncertainty_verified"])
    assert st["correction_rate_ratio"] == pytest.approx(expected)


def test_B14_empty_stats(jm: JM, space: str) -> None:
    r = jm.read(space, "verify/stats")
    assert r["total_verified"] == 0 and r["correction_rate_ratio"] is None


def test_B15_rl_loop(jm: JM, space: str) -> None:
    rows = [jm.score(space, 0.05 + i * 0.09) for i in range(10)]
    for row in jm.read(space, "verify/queue?limit=5"):
        jm.verify(space, row)
    pending = {r["receipt_id"] for r in jm.read(space, "verify/queue")}
    for row in [r for r in rows if r["receipt_id"] in pending][:2]:
        jm.correct(space, row)
    st = jm.read(space, "verify/stats")
    assert st["total_verified"] == 5 and st["verification_rate"] == 0.5
    assert (
        jm.read(space, "feedback/stats")["explicit_count"] == 2
        and jm.gate(space)["verified"] == 5
    )


def test_C01_create(jm: JM) -> None:
    with pair(jm) as (a, b):
        link = jm.link(a, b)
        assert link["source_space_id"] == a and link["target_space_id"] == b


def test_C02_list(jm: JM) -> None:
    with pair(jm) as (a, b):
        link = jm.link(a, b)
        (row,) = jm.read(a, "chain")["chains"]
        assert row["chain_id"] == link["chain_id"] and row["propagation_count"] == 0


def test_C03_delete(jm: JM) -> None:
    with pair(jm) as (a, b):
        link = jm.link(a, b)
        jm.call("DELETE", f"v1/spaces/{a}/chain/" + link["chain_id"], status=204)
        assert jm.read(a, "chain")["chains"] == []


def test_C04_cross_tenant(tenants: dict[str, JM]) -> None:
    jm = tenants["1"]
    with jm.space() as a, tenants["2"].space() as b:
        jm.link(a, b, 403)


def test_C05_invalid_mapping(jm: JM) -> None:
    with pair(jm) as (a, b):
        jm.link(a, b, 422, field="undeclared")


def test_C06_cycle(jm: JM) -> None:
    with pair(jm) as (a, b):
        jm.link(a, b)
        jm.link(b, a, 422)


def test_C07_propagation(jm: JM) -> None:
    with pair(jm) as (a, b):
        row = confirm_chain(jm, a, b)
        history = jm.read(a, "chain/history")["events"]
        assert any(
            e["receipt_id"] == row["receipt_id"]
            and e["target_space_id"] == b
            and e["status"] == "success"
            for e in history
        )


def test_C08_mapped_factor(jm: JM) -> None:
    with pair(jm) as (a, b):
        confirm_chain(jm, a, b)
        assert jm.read(a, "chain/history")["events"][0]["factors_written"] == {
            "risk": 0.81
        }


def test_C09_history(jm: JM) -> None:
    with pair(jm) as (a, b):
        sc = confirm_chain(jm, a, b)
        (event,) = jm.read(a, "chain/history")["events"]
        assert event["receipt_id"] == sc["receipt_id"] and event[
            "propagated_at"
        ].endswith("Z")


def test_C10_stop_propagation(jm: JM) -> None:
    with pair(jm) as (a, b):
        confirm_chain(jm, a, b)
        (link,) = jm.read(a, "chain")["chains"]
        jm.call("DELETE", f"v1/spaces/{a}/chain/" + link["chain_id"], status=204)
        jm.verify(a, jm.score(a, ref="after-removal"))
        assert jm.score(b, ref="after-removal")["propagated_factors"] == {}


def test_C11_target_score(jm: JM) -> None:
    with pair(jm) as (a, b):
        confirm_chain(jm, a, b)
        assert jm.score(b, 0.01, ref="handoff")["propagated_factors"] == {"risk": 0.81}


def test_C12_fanout(jm: JM) -> None:
    with pair(jm) as (a, b):
        with jm.space() as c:
            jm.link(a, b)
            jm.link(a, c)
            assert {r["target_space_id"] for r in jm.read(a, "chain")["chains"]} == {
                b,
                c,
            }


def test_D01_dates(tenants: dict[str, JM]) -> None:
    jm = tenants["3"]
    with jm.space(effective_from="2026-01-01", effective_until="2027-01-01") as a:
        cfg = next(
            r["config"] for r in jm.call("GET", "v1/spaces")["items"] if r["id"] == a
        )
        assert (cfg["effective_from"], cfg["effective_until"]) == (
            "2026-01-01",
            "2027-01-01",
        )


def test_D02_invalid_dates(tenants: dict[str, JM]) -> None:
    tenants["3"].call(
        "POST",
        "v1/spaces",
        dict(
            name="bad-window",
            categories=["routine"],
            actions=["hold", "accept"],
            factors=["risk"],
            oracle_policy="nearest",
            effective_from="2027-01-01",
            effective_until="2026-12-31",
        ),
        422,
    )


def test_D03_route(tenants: dict[str, JM]) -> None:
    jm = tenants["3"]
    with jm.space(effective_from="2026-01-01") as a:
        assert jm.call("GET", "v1/spaces/route?as_of=2026-07-01")["id"] == a


def test_D04_gap(tenants: dict[str, JM]) -> None:
    jm = tenants["3"]
    with jm.space(effective_from="2027-01-01"):
        jm.call("GET", "v1/spaces/route?as_of=2026-12-31", status=404)


def test_D05_unbounded(tenants: dict[str, JM]) -> None:
    jm = tenants["3"]
    with jm.space() as a:
        for day in ("1900-01-01", "2099-12-31"):
            assert jm.call("GET", "v1/spaces/route?as_of=" + day)["id"] == a


def test_D06_routed_score(tenants: dict[str, JM]) -> None:
    jm = tenants["3"]
    with jm.space(effective_until="2027-01-01") as a:
        row = jm.score(a, day="2026-10-21")
        assert row["routed_space_id"] == a and UUID(row["receipt_id"])


def test_D07_boundary(jm: JM) -> None:
    with pair(jm) as (a, b):
        assert jm.score(a, day="2026-12-31")["routed_space_id"] == a
        assert jm.score(b, day="2027-01-01")["routed_space_id"] == b


def test_D08_new_gate(jm: JM) -> None:
    with pair(jm) as (a, b):
        jm.earn(a)
        assert (
            jm.gate(a)["status"] == "OPEN"
            and jm.gate(b)["verified"] == 0
            and jm.gate(b)["status"] == "CLOSED"
        )


def test_D09_old_gate(jm: JM) -> None:
    with jm.space(effective_until="2027-01-01") as a:
        jm.earn(a)
        before = jm.gate(a)
        with jm.space(effective_from="2027-01-01") as b:
            jm.verify(b, jm.score(b))
            assert jm.gate(a) == before


def test_D10_adjacent(jm: JM) -> None:
    with pair(jm) as (a, b):
        for day, sid in (("2026-12-31", a), ("2027-01-01", b)):
            assert [
                r["id"] for r in jm.call("GET", "v1/spaces?as_of=" + day)["items"]
            ] == [sid]


def test_E01_empty(tenants: dict[str, JM]) -> None:
    jm = tenants["4"]
    with jm.space() as sid:
        assert jm.read(sid, "cohorts")["cohorts"] == []


def test_E02_agent_decisions(tenants: dict[str, JM]) -> None:
    jm = tenants["4"]
    with jm.space() as sid:
        agent, rows = cohort_sample(jm, sid)
        assert (
            len({r["receipt_id"] for r in rows}) == 10
            and jm.read(sid, "cohorts")["cohorts"][0]["decision_count"] == 10
        )


def test_E03_verified(tenants: dict[str, JM]) -> None:
    jm = tenants["4"]
    with jm.space() as sid:
        agent, rows = cohort_sample(jm, sid)
        assert jm.read(sid, "cohorts")["cohorts"][0]["verified_count"] == 8


def test_E04_agent_accuracy(tenants: dict[str, JM]) -> None:
    jm = tenants["4"]
    with jm.space() as sid:
        agent, rows = cohort_sample(jm, sid)
        (item,) = jm.read(sid, "cohorts")["cohorts"]
        assert item["group_key"] == agent and item["accuracy"] == 0.75


def test_E05_category(tenants: dict[str, JM]) -> None:
    jm = tenants["4"]
    with jm.space() as sid:
        agent, rows = cohort_sample(jm, sid)
        (item,) = jm.read(sid, "cohorts?group_by=category")["cohorts"]
        assert item["group_key"] == "routine" and item["verified_count"] == 8


def test_E06_detail(tenants: dict[str, JM]) -> None:
    jm = tenants["4"]
    with jm.space() as sid:
        agent, rows = cohort_sample(jm, sid)
        item = jm.read(sid, "cohorts/" + agent)
        assert (
            item["agent_id"] == agent
            and len(item["timeline"]) == 10
            and item["per_category"][0]["accuracy"] == 0.75
        )


def test_E07_stable(tenants: dict[str, JM]) -> None:
    jm = tenants["4"]
    with jm.space() as sid:
        agent, rows = cohort_sample(jm, sid)
        assert not jm.read(sid, "cohorts/alerts")["alerts"]


def test_E08_degrade(tenants: dict[str, JM]) -> None:
    jm = tenants["4"]
    with jm.space() as sid:
        agent, rows = cohort_sample(jm, sid)
        for _ in range(5):
            jm.verify(sid, jm.score(sid, agent=agent), False)
        assert jm.read(sid, "cohorts")["cohorts"][0]["accuracy"] == pytest.approx(
            6 / 13, abs=0.0001
        )


def test_E09_regression_alert(tenants: dict[str, JM]) -> None:
    jm = tenants["4"]
    with jm.space() as sid:
        agent = str(UUID(int=71))
        jm.earn(sid, 40)
        for _ in range(5):
            jm.verify(sid, jm.score(sid, agent=agent), False)
        alerts = jm.read(sid, "cohorts/alerts")["alerts"]
        assert any(
            r["agent_id"] == agent
            and r["alert_type"] == "shadow_divergence"
            and r["delta"] < 0
            for r in alerts
        )


def test_E10_recovery(tenants: dict[str, JM]) -> None:
    jm = tenants["4"]
    with jm.space() as sid:
        agent = str(UUID(int=71))
        jm.earn(sid, 40)
        for _ in range(5):
            jm.verify(sid, jm.score(sid, agent=agent), False)
        assert any(
            r["agent_id"] == agent for r in jm.read(sid, "cohorts/alerts")["alerts"]
        )
        for _ in range(30):
            jm.verify(sid, jm.score(sid, agent=agent))
        assert not any(
            r["agent_id"] == agent for r in jm.read(sid, "cohorts/alerts")["alerts"]
        )


def test_F01_empty(tenants: dict[str, JM]) -> None:
    jm = fresh(tenants, "F")
    with jm.space() as sid:
        r = jm.read(sid, "transfer/readiness")
        assert not r["transfer_ready"] and r["verified_count"] == 0


def test_F02_qualified(jm: JM) -> None:
    with jm.space() as sid:
        jm.earn(sid, 50)
        r = jm.read(sid, "transfer/readiness")
        assert r["transfer_ready"] and r["verified_count"] == 50


def test_F03_preview(jm: JM) -> None:
    with pair(jm) as (a, b):
        r = jm.read(a, "transfer/preview?target=" + b)
        assert r["compatible"] and r["will_transfer"]["centroid_count"] == 4


def test_F04_cross_tenant(tenants: dict[str, JM]) -> None:
    jm = tenants["1"]
    with jm.space() as a, tenants["2"].space() as b:
        jm.call("GET", f"v1/spaces/{a}/transfer/preview?target={b}", status=403)


def test_F05_apply(jm: JM) -> None:
    with pair(jm) as (a, b):
        jm.earn(a, 50)
        r = apply(jm, a, b)
        assert (
            r["applied"]
            and r["donor_provenance"]["donor_space_id"] == a
            and r["donor_provenance"]["donor_verified_count"] == 50
            and UUID(r["transfer_id"])
        )
        assert jm.read(b, "transfer/history")["items"][0]["id"] == r["transfer_id"]


def test_F06_history(jm: JM) -> None:
    with pair(jm) as (a, b):
        r = apply(jm, a, b)
        assert (
            jm.read(a, "transfer/history")["transfers"][0]["transfer_id"]
            == r["transfer_id"]
        )
        assert jm.read(b, "transfer/history")["items"][0]["id"] == r["transfer_id"]


def test_F07_recipient_closed(jm: JM) -> None:
    with pair(jm) as (a, b):
        jm.earn(a)
        apply(jm, a, b)
        assert jm.gate(b)["status"] == "CLOSED" and jm.gate(b)["verified"] == 0


def test_F08_transferred_scores(jm: JM) -> None:
    with jm.space(prior=[1.0, 0.0, 1.0, 0.0]) as a, jm.space() as b:
        donor = jm.score(a, 0.01)
        before = jm.score(b, 0.01)
        assert before["action"] != donor["action"]
        jm.call(
            "POST",
            f"v1/spaces/{b}/transfer/apply",
            dict(donor_space_id=a, confirm_overwrite=True),
        )
        assert jm.score(b, 0.01)["ranked"] == donor["ranked"]


def test_G01_default(tenants: dict[str, JM]) -> None:
    jm = fresh(tenants, "G")
    with jm.space() as sid:
        assert jm.read(sid, "scorer/diagnostics")["scorer_type"] == "profile"


def test_G02_glvq(tenants: dict[str, JM]) -> None:
    jm = fresh(tenants, "G")
    with jm.space(scorer_type="glvq") as sid:
        assert jm.read(sid, "scorer/diagnostics")["scorer_type"] == "glvq"


def test_G03_distances(tenants: dict[str, JM]) -> None:
    jm = fresh(tenants, "G")
    with jm.space(scorer_type="glvq") as sid:
        ranked = jm.score(sid)["ranked"]
        assert len(ranked) == 2 and all(r["distance"] >= 0 for r in ranked)


def test_G04_empty_diagnostics(tenants: dict[str, JM]) -> None:
    jm = fresh(tenants, "G")
    with jm.space() as sid:
        d = jm.read(sid, "scorer/diagnostics")
        assert d["confidence"] == "insufficient_data" and all(
            c["decision_count"] == 0 for c in d["categories"]
        )


def test_G05_diagnostics_counts(tenants: dict[str, JM]) -> None:
    jm = fresh(tenants, "G")
    with jm.space() as sid:
        jm.verify(sid, jm.score(sid))
        c = jm.read(sid, "scorer/diagnostics")["categories"][0]
        assert c["decision_count"] == c["verified_count"] == 1


def test_G06_switch_resets_gate(tenants: dict[str, JM]) -> None:
    jm = fresh(tenants, "G")
    with jm.space() as sid:
        jm.earn(sid)
        assert jm.gate(sid)["status"] == "OPEN"
        jm.call("PUT", "v1/spaces/" + sid, {"scorer_type": "glvq"})
        assert jm.gate(sid)["status"] == "CLOSED" and jm.gate(sid)["verified"] == 0


def test_G07_switch_preserves_receipt(tenants: dict[str, JM]) -> None:
    jm = fresh(tenants, "G")
    with jm.space() as sid:
        receipt = jm.score(sid)["receipt_id"]
        jm.call("PUT", "v1/spaces/" + sid, {"scorer_type": "glvq"})
        assert receipt in [r["receipt_id"] for r in jm.read(sid, "verify/queue")]


def test_G08_score_after_switch(tenants: dict[str, JM]) -> None:
    jm = fresh(tenants, "G")
    with jm.space() as sid:
        jm.call("PUT", "v1/spaces/" + sid, {"scorer_type": "glvq"})
        assert jm.read(sid, "scorer/diagnostics")["scorer_type"] == "glvq"
        assert len(jm.score(sid)["ranked"]) == 2


def test_H01_shell() -> None:
    r = httpx.get(BASE + "/brain/", timeout=60)
    assert r.status_code == 200 and 'id="root"' in r.text


def test_H02_docs() -> None:
    r = httpx.get(BASE + "/docs", timeout=60)
    assert r.status_code == 200 and "SwaggerUIBundle" in r.text


def test_H03_deep_health(jm: JM) -> None:
    r = jm.call("GET", "health/deep")
    assert r["status"] == "ok" and all(
        r["timings"][k] >= 0 for k in ("create_ms", "score_ms", "delete_ms")
    )


def test_H04_schema(jm: JM) -> None:
    r = jm.call("GET", "openapi.json")
    assert r["openapi"].startswith("3.") and any(
        k.endswith("/verify/queue") for k in r["paths"]
    )


def test_H05_static_assets() -> None:
    with httpx.Client(timeout=60) as client:
        shell = client.get(BASE + "/brain/")
        assets = re.findall(r'(?:src|href)="(/jm/brain/assets/[^"]+)"', shell.text)
        assert assets
        for asset in assets:
            response = client.get(BASE.removesuffix("/jm") + asset)
            assert (
                response.status_code == 200
                and len(response.content) > 100
                and "text/html" not in response.headers["content-type"]
            )


def test_I01_chain_uncertainty(jm: JM) -> None:
    with pair(jm) as (a, b):
        confirm_chain(jm, a, b)
        assert jm.read(b, "verify/queue") == []
        scored = jm.score(b, 0.12, ref="handoff")
        queue = jm.read(b, "verify/queue")
        assert (
            queue[0]["receipt_id"] == scored["receipt_id"]
            and queue[0]["factors"]["risk"] != 0.12
        )


def test_I02_policy_cohorts(jm: JM) -> None:
    with pair(jm) as (a, b):
        for sid, num, day in [(a, 101, "2026-12-31"), (b, 102, "2027-01-01")]:
            scored = jm.score(sid, day=day, agent=str(UUID(int=num)))
            assert scored["routed_space_id"] == sid
            jm.verify(sid, scored)
        for sid, num in [(a, 101), (b, 102)]:
            rows = jm.read(sid, "cohorts")["cohorts"]
            assert [row["group_key"] for row in rows] == [str(UUID(int=num))] and rows[
                0
            ]["verified_count"] == 1


def test_I03_glvq_uncertainty(tenants: dict[str, JM]) -> None:
    jm = fresh(tenants, "I")
    with jm.space() as sid:
        jm.call("PUT", "v1/spaces/" + sid, {"scorer_type": "glvq"})
        r = jm.score(sid)
        d = [rank["distance"] for rank in r["ranked"]]
        assert r["uncertainty_score"] == pytest.approx(
            min(d) * len(d) / sum(d) if sum(d) else 1.0
        )


def test_I04_pipeline(tenants: dict[str, JM]) -> None:
    jm = fresh(tenants, "I")
    with jm.space() as sid:
        agent = str(UUID(int=47))
        issued = [jm.score(sid, i / 10, agent=agent) for i in range(10)]
        queue = jm.read(sid, "verify/queue?limit=5")
        assert len(queue) == 5
        for row in queue:
            jm.verify(sid, row)
        pending = [
            r for r in issued if r["receipt_id"] not in {q["receipt_id"] for q in queue}
        ]
        for r in pending[:2]:
            jm.correct(sid, r)
        assert jm.gate(sid)["verified"] == 5
        assert jm.read(sid, "cohorts")["cohorts"][0]["verified_count"] == 5


def test_I05_transfer_verification(jm: JM) -> None:
    with pair(jm) as (a, b):
        jm.earn(a)
        apply(jm, a, b)
        assert jm.gate(b)["verified"] == 0
        jm.verify(b, jm.score(b))
        assert jm.gate(b)["verified"] == 1 and jm.gate(a)["verified"] == 20
