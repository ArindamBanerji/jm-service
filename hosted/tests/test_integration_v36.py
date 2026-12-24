"""Release scenarios across the real hosted routes, with isolated development tenants."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy.exc import TimeoutError as PoolTimeout

from jm_hosted.scoring.uncertainty import uncertainty_score
from tests.ops_helpers import account, set_plan
from tests.p3_helpers import tenant


pytestmark = pytest.mark.usefixtures("paid_memory_tenants")


class Workspace:
    def __init__(self, client, headers):
        self.client = client
        self.headers = headers

    def call(self, method, path, payload=None, status=200):
        res = self.client.request(
            method,
            "/v1/" + path,
            headers={**self.headers, "Idempotency-Key": str(uuid4())},
            json=payload,
        )
        assert res.status_code == status, (path, res.status_code, res.text)
        return res.json()

    def space(self, name, **extra):
        return self.call(
            "POST",
            "spaces",
            dict(
                name=name,
                categories=["claims"],
                actions=["allow", "hold"],
                factors=["risk"],
                prior=[0.0, 1.0],
                oracle_policy="fixture",
                **extra,
            ),
            201,
        )["id"]

    def issue(self, sid, value=0.5, ref="policy-case", agent=None, day=None):
        data = dict(
            reference={"reference_id": ref}, category="claims", factors={"risk": value}
        )
        if agent:
            data["agent_id"] = agent
        if day:
            data["as_of"] = day
        return self.call("POST", "score" if day else f"spaces/{sid}/score", data, 201)

    def verify(self, sid, score):
        return self.call(
            "POST",
            f"spaces/{sid}/verify",
            dict(
                receipt_id=score["receipt_id"],
                evidence_id="final",
                observed_at=datetime.now(timezone.utc).isoformat(),
                executed_action=score.get("action") or score["recommended_action"],
            ),
        )

    def open_gate(self, sid):
        for _ in range(30):
            result = self.verify(sid, self.issue(sid, 0.1, ref="qualification"))
            if result["learned"]:
                return
        pytest.fail("Source did not qualify")

    def read(self, sid, path):
        return self.call("GET", f"spaces/{sid}/{path}")

    def link(self, a, b):
        self.call(
            "POST",
            f"spaces/{a}/chain",
            dict(target_space_id=b, factor_mapping={"risk": "risk"}),
            201,
        )


@pytest.fixture
def work(client, headers, monkeypatch):
    monkeypatch.setattr("jm_hosted.routers.spaces.enforce_space_limit", lambda *_: None)
    return Workspace(client, headers)


def policies(w):
    return w.space("old", effective_until="2027-01-01"), w.space(
        "new", effective_from="2027-01-01"
    )


def test_int01_chained_factor_changes_queue_priority(work):
    a, b = work.space("source"), work.space("target")
    work.link(a, b)
    work.open_gate(a)
    low = work.issue(b, 0.0, ref="control")
    work.verify(a, work.issue(a))
    received = work.issue(b, 0.0)
    assert received["propagated_factors"] == {"risk": 0.5}
    top, last = work.read(b, "verify/queue")
    assert (
        top["receipt_id"] == received["receipt_id"]
        and last["receipt_id"] == low["receipt_id"]
    )
    assert top["uncertainty_score"] > last["uncertainty_score"]


def test_int02_policy_cohort_isolation(work):
    a, b = policies(work)
    for sid, day, n in [(a, "2026-12-31", 2), (b, "2027-01-01", 1)]:
        agent = str(uuid4())
        for _ in range(n):
            r = work.issue(None, agent=agent, day=day)
            assert r["routed_space_id"] == sid
            work.verify(sid, r)
        (row,) = work.read(sid, "cohorts")["cohorts"]
        assert row["group_key"] == agent and row["verified_count"] == n


def test_int03_glvq_queue_uses_issued_distances(work):
    sid = work.space("multi")
    work.call(
        "PUT", "spaces/" + sid, dict(scorer_type="glvq", prototypes_per_category=4)
    )
    scores = [work.issue(sid, v) for v in [0.13, 0.5, 0.89]]
    expected = {
        r["receipt_id"]: uncertainty_score(x["distance"] for x in r["ranked"])
        for r in scores
    }
    assert {
        r["receipt_id"]: r["uncertainty_score"] for r in work.read(sid, "verify/queue")
    } == expected


def test_int04_mismatched_transfer_geometry(work):
    a, b = work.space("teacher"), work.space("learner", scorer_type="glvq")
    response = work.read(a, "transfer/preview?target=" + b)
    assert not response["compatible"]
    r = work.client.post(
        f"/v1/spaces/{b}/transfer/apply",
        headers=work.headers,
        json={"donor_space_id": a},
    )
    assert r.status_code in (409, 422) and r.json()["detail"]
    assert work.read(b, "gate")["categories"][0]["verified"] == 0


def test_int05_chained_policy_alerts_are_local(work, monkeypatch):
    set_plan(work.client, "tenant-a", "business")  # Multiple monitored cohorts.
    a, b = policies(work)
    work.link(a, b)
    work.open_gate(a)
    work.verify(a, work.issue(None, 0.4, day="2026-12-31"))
    agents = {str(uuid4()) for _ in range(3)}
    for agent in agents:
        row = work.issue(None, 0.1, agent=agent, day="2027-01-01")
        assert row["propagated_factors"] == {"risk": 0.4}
        work.verify(b, row)
    future = datetime.now(timezone.utc) + timedelta(days=9)
    monkeypatch.setattr("jm_hosted.routers.cohorts.server_now", lambda: future)
    alerts = work.read(b, "cohorts/alerts")["alerts"]
    assert {r["agent_id"] for r in alerts if r["alert_type"] == "stale"} == agents
    assert not agents.intersection(
        r["agent_id"] for r in work.read(a, "cohorts/alerts")["alerts"]
    )


def test_int06_full_expert_pipeline(work):
    a, b = work.space("donor"), work.space("recipient")
    agent = str(uuid4())
    for i in range(20):
        work.issue(a, i / 20, agent=agent)
    for row in work.read(a, "verify/queue"):
        work.verify(a, row)
    assert work.read(a, "cohorts")["cohorts"][0]["verified_count"] == 10
    pending = work.read(a, "verify/queue")[0]
    work.call(
        "POST",
        f"spaces/{a}/feedback",
        dict(
            receipt_id=pending["receipt_id"],
            queue_review=True,
            correct_action="hold"
            if pending["recommended_action"] == "allow"
            else "allow",
        ),
    )
    assert work.read(a, "gate")["categories"][0]["status"] == "CLOSED"
    work.open_gate(a)
    work.call("POST", f"spaces/{b}/transfer/apply", dict(donor_space_id=a))
    (row,) = work.read(b, "gate")["categories"]
    assert row["status"] == "CLOSED" and row["verified"] == 0


def test_int07_scorer_switch_preserves_chain(work):
    set_plan(work.client, "tenant-a", "business")  # GLVQ scorer selection.
    a, b = work.space("upstream"), work.space("downstream")
    work.link(a, b)
    work.open_gate(a)
    work.call("PUT", "spaces/" + b, dict(scorer_type="glvq"))
    work.verify(a, work.issue(a, 0.7))
    assert work.issue(b, 0.1)["propagated_factors"] == {"risk": 0.7}
    assert work.read(b, "scorer/diagnostics")["scorer_type"] == "glvq"


def test_int08_policy_boundary_under_load(work):
    a, b = policies(work)
    work.open_gate(a)
    days = ["2026-12-31", "2027-01-01"] * 5
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda day: work.issue(None, day=day), days))
    assert [r["routed_space_id"] for r in results] == [a, b] * 5
    assert len({r["receipt_id"] for r in results}) == 10
    assert work.read(b, "gate")["categories"][0]["status"] == "CLOSED"


@pytest.mark.parametrize("backend", ["client", "db_client"])
def test_feedback_history_pages_preserve_order_and_utc(request, backend):
    client = request.getfixturevalue(backend)
    headers = (
        tenant(client)[1]
        if backend == "db_client"
        else request.getfixturevalue("headers")
    )
    w = Workspace(client, headers)
    sid = w.space("history")
    w.call("PUT", f"spaces/{sid}/feedback/config", {"enabled": True})
    receipts = []
    for ref in ("first", "second"):
        score = w.issue(sid, ref=ref)
        receipts.append(score["receipt_id"])
        w.call(
            "POST",
            f"spaces/{sid}/feedback",
            dict(
                receipt_id=score["receipt_id"],
                queue_review=True,
                correct_action="hold" if score["action"] == "allow" else "allow",
            ),
        )
    for offset, expected in enumerate(reversed(receipts)):
        (item,) = w.read(sid, f"feedback/history?limit=1&offset={offset}")["items"]
        assert item["receipt_id"] == expected and item["created_at"].endswith("Z")
    assert not w.read(sid, "feedback/history?offset=2")["items"]


def test_release_feature_access_by_role(db_client):
    tid, owner = tenant(db_client)
    set_plan(db_client, tid, "pro")
    work = Workspace(db_client, owner)
    sid = work.space("permissions", effective_from="2026-01-01")
    base = f"/v1/spaces/{sid}"
    for path in (
        "/v1/spaces/route?as_of=2026-12-31",
        base + "/chain",
        base + "/cohorts",
        base + "/transfer/history",
        base + "/verify/queue",
        base + "/scorer/diagnostics",
    ):
        assert db_client.get(path).status_code == 401
        assert db_client.get(path, headers=owner).status_code == 200
    response = db_client.post(
        f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "verifier"}
    )
    reviewer = {"Authorization": "Bearer " + response.json()["api_key"]}
    for method, path, body in (
        ("PUT", base, {"scorer_type": "glvq"}),
        ("POST", base + "/transfer/apply", {"donor_space_id": sid}),
        (
            "POST",
            base + "/chain",
            {"target_space_id": sid, "factor_mapping": {"risk": "risk"}},
        ),
        ("PATCH", base, {"effective_until": "2027-01-01"}),
    ):
        assert (
            db_client.request(method, path, headers=reviewer, json=body).status_code
            == 403
        )
    assert work.read(sid, "scorer/diagnostics")["scorer_type"] == "profile"


def test_policy_route_recovers_after_pool_timeout(db_client, monkeypatch):
    _, headers = account(db_client, "pro")
    w = Workspace(db_client, headers)
    sid = w.space("route-recovery", effective_from="2026-01-01")
    path = "/v1/spaces/route?as_of=2026-12-31"
    with monkeypatch.context() as fault:

        def exhausted(*args, **kwargs):
            raise PoolTimeout("pool exhausted")

        fault.setattr(db_client.app.state.store, "sessions", exhausted)
        assert db_client.get(path, headers=headers).status_code == 503
    result = db_client.get(path, headers=headers)
    assert result.status_code == 200 and result.json()["id"] == sid


def test_all_hosted_route_methods_in_railway_app(client, monkeypatch):
    from pathlib import Path
    from fastapi.routing import iter_route_contexts

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from combined_app import app

    def operations(application):
        return {
            (r.path, method)
            for r in iter_route_contexts(application.routes)
            if getattr(r.endpoint, "__module__", "").startswith("jm_hosted.routers.")
            for method in r.methods or ()
        }

    local = operations(client.app)
    railway = operations(app)
    assert len(local) > 100
    expected = {
        (path if path.startswith("/jm/") else "/jm" + path, method)
        for path, method in local
    }
    assert railway == expected


@pytest.mark.parametrize(
    "endpoint",
    ["chain", "cohorts", "transfer/readiness", "verify/queue", "scorer/diagnostics"],
)
def test_storage_read_recovers_after_pool_timeout(db_client, monkeypatch, endpoint):
    _, headers = account(db_client, "pro")
    w = Workspace(db_client, headers)
    sid = w.space("recovery")
    with monkeypatch.context() as fault:

        def exhausted(*args, **kwargs):
            raise PoolTimeout("pool exhausted")

        fault.setattr(db_client.app.state.store, "sessions", exhausted)
        assert (
            db_client.get(f"/v1/spaces/{sid}/{endpoint}", headers=headers).status_code
            == 503
        )
    assert (
        db_client.get(f"/v1/spaces/{sid}/{endpoint}", headers=headers).status_code
        == 200
    )
