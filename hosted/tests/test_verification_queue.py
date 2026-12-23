"""Space-scoped issuance ordering and rolling verification coverage, in memory and SQL."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select, update

from jm_hosted.db.models import decisions
from tests.p2_helpers import score_case
from tests.ops_helpers import account
from tests.p3_helpers import tenant
from tests.test_uncertainty import body, create, verify


pytestmark = pytest.mark.usefixtures("paid_memory_tenants")


@pytest.fixture(params=["client", "db_client"])
def review(request, headers):
    client = request.getfixturevalue(request.param)
    if request.param == "db_client":
        _, headers = tenant(client)
        client.app.state.settings.jm_rate_limit_exempt_keys.add(
            headers["Authorization"].removeprefix("Bearer ")
        )
    sid = create(client, headers)
    return client, headers, sid


def queue(review, **params):
    client, headers, sid = review
    r = client.get(f"/v1/spaces/{sid}/expert/queue", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def issue(review, value):
    client, headers, sid = review
    return score_case(client, sid, headers, body(value))


def stats(review):
    client, headers, sid = review
    r = client.get(f"/v1/spaces/{sid}/verify/stats", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_a01_c01_uses_issued_uncertainty(review):
    issued = [issue(review, v) for v in [0.05, 0.5, 0.2]]
    items = queue(review)["items"]
    assert [(r["receipt_id"], r["uncertainty_score"]) for r in items] == [
        (r["receipt_id"], r["uncertainty_score"])
        for r in sorted(issued, key=lambda s: s["uncertainty_score"], reverse=True)
    ]


def test_a02_c05_unknown_last_and_zero_is_measured(review, request):
    client, _, _ = review
    zero = issue(review, 0)
    old = issue(review, 0.5)
    rid = old["receipt_id"]
    if client.app.state.store is None:
        score = next(
            v["response"] for v in client.app.state.scores.values() if str(v["response"].receipt_id) == rid
        )
        del score.uncertainty_score
    else:
        engine = create_engine(request.getfixturevalue("migrated_url"))
        try:
            with engine.begin() as conn:
                match = decisions.c.receipt_id == rid
                saved = conn.execute(select(decisions.c.score_response).where(match)).scalar_one()
                assert isinstance(saved, dict)
                del saved["uncertainty_score"]
                conn.execute(update(decisions).where(match).values(score_response=saved))
        finally:
            engine.dispose()
    assert [(r["receipt_id"], r["uncertainty_score"]) for r in queue(review)["items"]] == [
        (zero["receipt_id"], 0),
        (rid, None),
    ]
    assert [r["receipt_id"] for r in queue(review, min_uncertainty=0)["items"]] == [zero["receipt_id"]]
    assert stats(review)["window_scored"] == 2


def test_a03_chronological_orders_and_paging(review):
    for value in [0.5, 0.05, 0.2]:
        issue(review, value)
    # OS timestamp precision differs. The public tie-breaker is receipt_id.
    ordered = sorted(queue(review)["items"], key=lambda r: (r["timestamp"], r["receipt_id"]))
    assert queue(review, sort="oldest")["items"] == ordered
    assert queue(review, sort="newest")["items"] == ordered[::-1]
    assert queue(review, sort="newest", offset=1, limit=1)["items"] == [ordered[1]]


def test_a04_minimum_inclusive(review):
    issue(review, 0.1)
    high = issue(review, 0.5)
    assert [r["receipt_id"] for r in queue(review, min_uncertainty=1)["items"]] == [high["receipt_id"]]


def test_a05_b05_empty(review):
    assert queue(review)["items"] == []
    measured = stats(review)
    assert measured["verification_rate"] == 0 and not measured["verification_budget_met"]


def test_a06_isolation(db_client):
    _, h1 = account(db_client, "starter")
    _, h2 = account(db_client, "starter")
    sid1, sid2 = create(db_client, h1), create(db_client, h2)
    issue((db_client, h1, sid1), 0.5)
    assert queue((db_client, h2, sid2))["items"] == []
    assert stats((db_client, h2, sid2))["window_scored"] == 0
    assert db_client.get(f"/v1/spaces/{sid1}/expert/queue", headers=h2).status_code == 404


def test_a06_sibling_spaces_have_independent_queues_and_budgets(client, headers, monkeypatch):
    monkeypatch.setattr("jm_hosted.routers.spaces.enforce_space_limit", lambda *_: None)
    first = (client, headers, create(client, headers))
    second = (client, headers, create(client, headers, name="Second queue"))
    final = issue(first, 0.5)
    pending = issue(second, 0.2)
    verify(*first, final)
    assert queue(first)["items"] == []
    assert [row["receipt_id"] for row in queue(second)["items"]] == [pending["receipt_id"]]
    assert stats(first)["verification_rate"] == 1
    assert stats(second)["verification_rate"] == 0


def test_b01_b02_b03_c02_threshold_and_final(review):
    client, headers, sid = review
    rows = [issue(review, 0.3) for _ in range(20)]
    before = queue(review)
    assert before["budget_warning"].startswith("Verification rate 0.0% is below the 5% threshold")
    verify(client, headers, sid, rows[0])
    after = queue(review, limit=100)
    assert rows[0]["receipt_id"] not in [r["receipt_id"] for r in after["items"]]
    assert after["verification_rate"] == 0.05 and after["verification_budget_met"]
    assert "budget_warning" not in after
    assert stats(review)["verification_rate"] == 0.05
    issue(review, 0.5)
    filtered = queue(review, min_uncertainty=1)
    assert filtered["budget_warning"].startswith("Verification rate 4.8%")
    assert filtered["verification_rate"] == 1 / 21


def test_b04_rolling_window_excludes_old_final(review):
    client, headers, sid = review
    oldest = issue(review, 0.3)
    verify(client, headers, sid, oldest)
    for _ in range(100):
        issue(review, 0.3)
    result = stats(review)
    assert (result["window_scored"], result["window_verified"], result["verification_rate"]) == (100, 0, 0)
    assert result["total_scored"] == 101 and result["total_verified"] == 1
    assert not queue(review)["verification_budget_met"]


def test_c03_correction_yield_on_labeled_sample(review):
    client, headers, sid = review
    # Fixture reviewers accept the clear cases and reject the ambiguous cases.
    labels = {}
    for value in [0.1, 0.5] * 4:
        s = issue(review, value)
        labels[s["receipt_id"]] = (s, value == 0.5)
    selected = queue(review, limit=4)["items"]
    verdicts = [
        verify(client, headers, sid, labels[r["receipt_id"]][0], override=labels[r["receipt_id"]][1])[
            "verdict"
        ]
        for r in selected
    ]
    assert verdicts.count("OVERRIDE") / len(verdicts) == 1 > sum(v for _, v in labels.values()) / len(labels)


def test_c04_confidence_offset_cannot_rerank(client, headers, monkeypatch):
    sid = create(client, headers)
    low = issue((client, headers, sid), 0.1)
    memory = getattr(client.app.state, "entity_memory", None)
    if memory is not None:

        async def negative_offset(_space, _entity):
            return -0.4

        monkeypatch.setattr(memory, "get_offset", negative_offset)
        shifted = score_case(client, sid, headers, {**body(0.1), "entity_id": "queue-fixture"})
        assert shifted["uncertainty_score"] == low["uncertainty_score"]
        assert shifted["confidence"] != low["confidence"]
    else:
        # Pre-EM-1 checkout: change confidence independently of issuance distance.
        entry = next(
            v for v in client.app.state.scores.values() if str(v["response"].receipt_id) == low["receipt_id"]
        )
        entry["response"] = entry["response"].model_copy(update={"confidence": 0.0})
    high = issue((client, headers, sid), 0.5)
    assert queue((client, headers, sid))["items"][0]["receipt_id"] == high["receipt_id"]


@pytest.mark.parametrize(
    "params", [{"sort": "random"}, {"min_uncertainty": -0.1}, {"min_uncertainty": "NaN"}]
)
def test_invalid_options(client, headers, params):
    sid = create(client, headers)
    assert client.get(f"/v1/spaces/{sid}/expert/queue", headers=headers, params=params).status_code == 422
