"""Fresh database-backed tenant and space per test, using the public HTTP lifecycle."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select

from jm_hosted.db.models import decisions, observations


class Pipeline:
    categories = ("escalate", "monitor", "discharge")
    actions = ("a", "b")

    def __init__(self, client):
        self.client = client
        registered = client.post("/register", json={"email": f"{uuid4()}@example.test"})
        assert registered.status_code == 201, registered.text
        key = registered.json()["api_key"]
        # Exercise the actual admission path while keeping long tests in a single minute.
        client.app.state.settings.jm_rate_limit_exempt_keys.add(key[:10])
        self.headers = {"Authorization": "Bearer " + key}
        space = client.post(
            "/v1/spaces",
            headers=self.headers,
            json={
                "name": "pipeline",
                "categories": self.categories,
                "actions": self.actions,
                "factors": ["risk"],
                "oracle_policy": "nearest",
            },
        )
        assert space.status_code == 201, space.text
        self.sid = space.json()["id"]
        self.path = f"/v1/spaces/{self.sid}"

    def post(self, route, payload, status=200):
        r = self.client.post(
            self.path + route, json=payload, headers={**self.headers, "Idempotency-Key": str(uuid4())}
        )
        assert r.status_code == status, (route, status, r.status_code, r.text)
        return r.json()

    def score(self, cat="escalate", x=0.5):
        # Alphabetic encoding avoids chance PII-like digit runs in random references.
        ref = uuid4().hex.translate(str.maketrans("0123456789", "ghijklmnop"))
        return self.post(
            "/score", {"reference": {"reference_id": ref}, "category": cat, "factors": {"risk": x}}, 201
        )

    def verify(self, score, action=None, status=200, **fields):
        return self.post(
            "/verify",
            {
                "receipt_id": score["receipt_id"],
                "executed_action": action or score["action"],
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "evidence_id": "observed",
                **fields,
            },
            status,
        )

    def pairs(self, n, cat="escalate"):
        return [self.verify(self.score(cat)) for _ in range(n)]

    def gate(self, cat="escalate"):
        r = self.client.get(self.path + "/gate", headers=self.headers)
        assert r.status_code == 200, r.text
        return next(g for g in r.json()["categories"] if g["category"] == cat)

    def feedback(self, score, status=200):
        return self.post(
            "/feedback", {"receipt_id": score["receipt_id"], "correct_action": alternate(score)}, status
        )

    def stats(self):
        r = self.client.get(self.path + "/feedback/stats", headers=self.headers)
        assert r.status_code == 200, r.text
        return r.json()


def alternate(score):
    return "b" if score["action"] == "a" else "a"


@pytest.fixture
def p(db_client):
    return Pipeline(db_client)


def test_fresh_space_score_returns_receipt(p):
    s = p.score()
    assert len(s["receipt_id"]) == 36 and s["revision"] == 0 and len(s["ranked"]) == 2, s


def test_fresh_space_verify_first_decision(p):
    v = p.verify(p.score())
    assert (v["verdict"], v["gate"]["verified"], v["revision"]) == ("CONFIRM", 1, 0), v


def test_fresh_space_verify_all_categories(p):
    for cat in p.categories:
        assert p.pairs(1, cat)[0]["gate"]["verified"] == 1, cat


def test_fresh_space_10_score_10_verify(p):
    assert [v["gate"]["verified"] for v in p.pairs(10)] == list(range(1, 11))


def test_fresh_space_verify_different_actions(p):
    for i, action in enumerate(p.actions, 1):
        v = p.verify(p.score(), action)
        assert (v["resolved_action"], v["gate"]["verified"]) == (action, i), v


def test_fresh_space_verify_idempotent(p):
    s = p.score()
    timestamp = datetime.now(timezone.utc).isoformat()
    assert p.verify(s, observed_at=timestamp) == p.verify(s, observed_at=timestamp)
    assert "Final judgment" in p.verify(s, alternate(s), evidence_id="another", status=409)["detail"]
    assert p.gate()["verified"] == 1


def test_fresh_space_verify_bad_receipt(p):
    assert (
        p.verify({"receipt_id": str(uuid4()), "action": "a"}, status=404)["detail"] == "Receipt not found"
    )
    for route in ("score", "verify"):
        invalid = p.client.post(f"/v1/spaces/None/{route}", headers=p.headers, json={})
        assert (invalid.status_code, invalid.json()["detail"]) == (422, "Invalid space ID"), invalid.text
    assert p.gate()["verified"] == 0


def test_fresh_space_verify_bad_evidence_id(p):
    s = p.score()
    for evidence in ("", "bad id"):
        assert p.verify(s, status=422, evidence_id=evidence)["detail"]
    assert p.gate()["verified"] == 0


def test_gate_opens_after_sufficient_verifications(p):
    gates = [v["gate"]["status"] for v in p.pairs(20)]
    assert gates == ["CLOSED"] * 19 + ["OPEN"]


def test_gate_counts_per_category(p):
    p.pairs(20)
    assert [(p.gate(c)["verified"], p.gate(c)["status"]) for c in p.categories] == [
        (20, "OPEN"),
        (0, "CLOSED"),
        (0, "CLOSED"),
    ]


def test_gate_alpha_decreases(p):
    assert p.pairs(1)[0]["gate"]["alpha"] == 1
    second = p.score()
    assert p.gate()["alpha"] == 0.5
    assert p.verify(second)["gate"]["alpha"] == 1


def test_gate_theta_computation(p):
    for v in p.pairs(8):
        g = v["gate"]
        assert g["theta"] == pytest.approx(23.53 / (g["alpha"] * g["verified"])), g


def test_gate_signal_computation(p):
    p.pairs(3)
    s = p.score()
    p.verify(s, alternate(s))
    p.score()
    g = p.gate()
    assert (g["q"], g["alpha"], g["signal"]) == pytest.approx((0.75, 0.8, 2.4)), g


def test_feedback_blocked_when_gate_closed(p):
    p.pairs(2)
    assert "OPEN" in p.feedback(p.score(), status=409)["detail"]
    assert p.stats()["total_events"] == 0


def test_feedback_accepted_when_gate_open(p):
    p.pairs(25)
    assert p.feedback(p.score(x=0.2))["applied"] is True
    assert p.stats()["preference_updates_applied"] == 1


def shift(p, cat="escalate"):
    before = p.score(cat, 0.2)
    assert before["action"] == "a", before
    assert p.feedback(before)["applied"]
    return p.score(cat, 0.2)


def test_feedback_shifts_scores(p):
    p.pairs(20)
    after = shift(p)
    assert after["action"] == "b" and after["confidence"] > 0.5, after


def test_feedback_shift_persists(p):
    p.pairs(20)
    shift(p)
    assert [p.score(x=0.2)["action"] for _ in range(10)] == ["b"] * 10


def test_feedback_bidirectional(p):
    p.pairs(20)
    current = shift(p)
    assert current["action"] == "b"
    for _ in range(5):
        assert p.feedback(current)["applied"]
        current = p.score(x=0.2)
        if current["action"] == "a":
            break
    assert current["action"] == "a" and current["revision"] >= 3, current


def test_feedback_compounding(p):
    p.pairs(20)
    receipts = [p.score(x=0.2) for _ in range(10)]
    assert {s["action"] for s in receipts} == {"a"}
    gains = []
    for i, s in enumerate(receipts, 1):
        assert p.feedback(s)["applied"]
        if i in (1, 5, 10):
            ranked = p.score(x=0.2)["ranked"]
            gains.append(next(item["probability"] for item in ranked if item["action"] == "b") - 0.5)
    assert 0 < gains[0] < gains[1] < gains[2], gains


def test_feedback_stats_increment(p):
    p.pairs(20)
    for count in range(1, 4):
        p.feedback(p.score(x=0.2))
        assert p.stats()["explicit_count"] == count


def test_feedback_idempotent(p):
    p.pairs(20)
    s = p.score(x=0.2)
    assert p.feedback(s)["applied"]
    assert p.feedback(s, status=409)["detail"] == "Correction already recorded for this receipt"
    assert p.stats()["preference_updates_applied"] == 1
    changed = p.post("/feedback", {"receipt_id": s["receipt_id"], "correct_action": s["action"]})
    assert changed["applied"] and p.stats()["preference_updates_applied"] == 2


def test_conservation_gate_prevents_premature_learning(p):
    before = p.score(x=0.2)
    for _ in range(19):
        s = p.score(x=0.2)
        v = p.verify(s, alternate(s))
        assert v["revision"] == 0 and not v["learned"], v
    assert p.score(x=0.2)["ranked"] == before["ranked"]


def test_conservation_alpha_bounds(p):
    receipts = [p.score() for _ in range(5)]
    assert p.gate()["alpha"] == 0
    assert [p.verify(s)["gate"]["alpha"] for s in receipts] == pytest.approx([0.2, 0.4, 0.6, 0.8, 1])


def test_conservation_verified_count_matches_db(p, migrated_url):
    p.pairs(8)
    p.score()
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as conn:
            n = conn.scalar(
                select(func.count())
                .select_from(observations.join(decisions))
                .where(decisions.c.space_id == p.sid, observations.c.verdict != "NO_LABEL")
            )
        assert n == p.gate()["verified"] == 8
    finally:
        engine.dispose()


def test_conservation_gate_reopens(p):
    for i in range(20):
        s = p.score()
        p.verify(s, s["action"] if i < 2 else alternate(s))
    g = p.gate()
    assert (g["verified"], g["q"], g["status"]) == (20, 0.1, "OPEN"), g
    pending = [p.score() for _ in range(10)]
    g = p.verify(pending[0], alternate(pending[0]))["gate"]
    assert g["q"] == pytest.approx(2 / 21) and g["signal"] < g["theta"], g
    assert g["status"] == "CLOSED", g
    for s in pending[1:]:
        p.verify(s)
    g = p.gate()
    assert (g["verified"], g["q"], g["status"]) == (30, 11 / 30, "OPEN"), g


def test_conservation_cross_category_isolation(p):
    before = p.gate("monitor")
    p.pairs(20)
    assert p.gate("monitor") == before and before["verified"] == 0


def test_full_rl_cycle(p):
    receipts = [p.score(x=0.2) for _ in range(50)]
    for s in receipts:
        p.verify(s)
    assert p.gate()["status"] == "OPEN"
    for s in receipts[:10]:
        assert p.feedback(s)["applied"]
    assert [p.score(x=0.2)["action"] for _ in range(10)] == ["b"] * 10
    assert p.stats()["preference_updates_applied"] == 10


def test_rl_with_mixed_outcomes(p):
    receipts = [p.score(x=0.2) for _ in range(50)]
    for i, s in enumerate(receipts):
        p.verify(s, s["action"] if i < 30 else alternate(s))
    g = p.gate()
    assert (g["verified"], g["q"], g["signal"]) == pytest.approx((50, 0.6, 30)), g
    after = p.score(x=0.2)
    assert after["revision"] > 0 and after["ranked"] != receipts[0]["ranked"], after


def test_rl_multiple_categories(p):
    for i, cat in enumerate(p.categories):
        assert p.score(cat, 0.2)["confidence"] == 0.5
        p.pairs(20, cat)
        assert shift(p, cat)["action"] == "b"
        assert p.stats()["preference_updates_applied"] == i + 1
    assert [p.gate(c)["verified"] for c in p.categories] == [20] * 3


def test_rl_concurrent_score_verify(p):
    def pair(i):
        return p.verify(p.score(p.categories[i % 3]))

    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(pair, range(12)))
    assert len({r["receipt_id"] for r in results}) == 12
    assert [p.gate(c)["verified"] for c in p.categories] == [4, 4, 4]
