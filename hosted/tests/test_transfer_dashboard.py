"""Exercise donor planning against real score, verify, apply, and gate endpoints."""
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, func, select

from jm_hosted.db.models import billing_accounts
from jm_hosted.scoring.transfer import transfer_log
from jm_hosted.scoring.transfer_analytics import TrajectoryEvent, compute_shadow_estimate
from tests.p3_helpers import tenant


class Desk:
    def __init__(self, client, headers):
        self.client, self.headers = client, headers
        self.next_day = date(2030, 1, 1)
        self.donor = self.create("North desk", prior=[.9, .1, .9, .1])
        self.target = self.create("South desk", prior=[.1, .9, .1, .9])

    def call(self, method, path, body=None):
        return self.client.request(method, "/v1/spaces" + path, json=body,
            headers={**self.headers, "Idempotency-Key": str(uuid4())})

    def create(self, name, **extra):
        start = self.next_day
        self.next_day += timedelta(days=1)
        r = self.call("POST", "", {"name": name, "categories": ["routine", "exception"],
            "actions": ["accept", "review"], "factors": ["severity"], "oracle_policy": "fixture",
            "effective_from": start.isoformat(), "effective_until": self.next_day.isoformat(), **extra})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def score(self, sid):
        r = self.call("POST", f"/{sid}/score", {"category": "routine", "reference": {"reference_id": "case"},
                                                "factors": {"severity": .9}})
        assert r.status_code == 201, r.text
        return r.json()

    def verify(self, sid, decision, wrong=False):
        action = decision["action"]
        if wrong:
            action = "review" if action == "accept" else "accept"
        r = self.call("POST", f"/{sid}/verify", {"receipt_id": decision["receipt_id"], "executed_action": action,
            "observed_at": datetime.now(timezone.utc).isoformat(), "evidence_id": "outcome"})
        assert r.status_code == 200, r.text
        return r.json()

    def earn(self, n, sid=None, wrong=False):
        sid = sid or self.donor
        for _ in range(n):
            self.verify(sid, self.score(sid), wrong)

    def apply(self, sid=None, overwrite=False):
        return self.call("POST", f"/{sid or self.target}/transfer/apply",
                         {"donor_space_id": self.donor, "confirm_overwrite": overwrite})

    def read(self, sid=None):
        r = self.call("GET", f"/{sid or self.donor}/transfer/readiness")
        assert r.status_code == 200, r.text
        return r.json()

    def preview(self, sid=None):
        return self.call("GET", f"/{self.donor}/transfer/preview?target={sid or self.target}")

    def history(self, sid=None):
        r = self.call("GET", f"/{sid or self.donor}/transfer/history")
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def desk(client, headers, monkeypatch):
    monkeypatch.setattr("jm_hosted.routers.spaces.enforce_space_limit", lambda *_: None)
    return Desk(client, headers)


@pytest.fixture
def db_desk(db_client, migrated_url):
    owner, headers = tenant(db_client)
    engine = create_engine(migrated_url)
    with engine.begin() as conn:
        conn.execute(billing_accounts.update().where(billing_accounts.c.tenant_id == owner)
            .values(pending_plan="pro", effective_at=func.now()))
    engine.dispose()
    return Desk(db_client, headers)


@pytest.mark.parametrize("opened", [None, 35, 100])
def test_shadow_ordinal(opened):
    timeline = []
    for i in range(1, 101):
        at = datetime(2026, 1, 1) + timedelta(seconds=i)
        timeline.extend([TrajectoryEvent(at, "OPEN" if i == opened else "CLOSED"), TrajectoryEvent(at, "issued")])
    assert compute_shadow_estimate(timeline) == opened


def test_empty_trajectory():
    assert compute_shadow_estimate([]) is None


def test_first_of_multiple_openings():
    at = datetime(2026, 1, 1)
    events = [TrajectoryEvent(at + timedelta(seconds=i), "issued") for i in range(1, 101)]
    events.extend(TrajectoryEvent(at + timedelta(seconds=i), "OPEN") for i in (45, 32))
    assert compute_shadow_estimate(reversed(events)) == 32


def test_empty_readiness(desk):
    r = desk.read()
    assert r["space_name"] == "North desk" and r["space_id"] == desk.donor
    assert not r["transfer_ready"] and r["verified_count"] == 0 and r["accuracy"] is None
    assert r["recommended_minimum"] == 50


def test_centroid_vectors_match_scorer(desk):
    desk.score(desk.donor)
    scorer = desk.client.app.state.scorers["tenant-a", UUID(desk.donor)]
    cats, actions, factors = scorer.mu.shape
    r = desk.read()
    assert (r["centroid_count"], r["factor_count"]) == (cats * actions, factors)


@pytest.mark.parametrize("count,ready", [(49, False), (50, True), (100, True), (103, True)])
def test_verified_threshold(desk, count, ready):
    desk.earn(count)
    r = desk.read()
    assert r["transfer_ready"] is ready and r["verified_count"] == count
    assert r["accuracy"] == 1 and r["categories"][0]["verified_count"] == min(count, 100)


def test_closed_gate_with_fifty_finals(desk):
    desk.earn(50, wrong=True)
    r = desk.read()
    assert r["accuracy"] == 0 and not r["transfer_ready"]
    assert all(g["gate_status"] == "CLOSED" for g in r["categories"])


def test_category_evidence(desk):
    desk.earn(20)
    routine, exception = desk.read()["categories"]
    assert (routine["name"], routine["gate_status"], routine["q"]) == ("routine", "OPEN", 1)
    assert routine["signal"] > 0
    assert exception["verified_count"] == 0 and exception["q"] is None


def test_preview_facts(desk):
    r = desk.preview().json()
    assert r["compatible"] and r["donor"] == desk.read()
    assert r["target"]["current_decision_count"] == r["target"]["current_verified_count"] == 0
    assert r["will_transfer"] == {"centroid_count": 4, "factor_coverage": {"severity": 4},
                                  "categories_with_centroids": ["routine", "exception"]}
    assert r["estimated_shadow_decisions"] is None


def test_incompatible_preview(desk):
    other = desk.create("Other", factors=["different"])
    result = desk.preview(other).json()
    assert not result["compatible"] and result["reasons"]
    assert result["will_transfer"]["centroid_count"] == 0


@pytest.mark.parametrize("target,code", [("self", 422), ("unknown", 404)])
def test_bad_target(desk, target, code):
    assert desk.preview(desk.donor if target == "self" else uuid4()).status_code == code


def test_foreign_target(db_desk):
    _, other_headers = tenant(db_desk.client)
    foreign = db_desk.client.post("/v1/spaces", headers=other_headers, json={"name":"Foreign", "categories":["routine"],
        "actions":["accept","review"],"factors":["severity"],"oracle_policy":"fixture"})
    assert foreign.status_code == 201
    assert db_desk.preview(foreign.json()["id"]).status_code == 403


def test_incoming_and_outgoing_history(desk):
    assert desk.history()["transfers"] == []
    r = desk.apply().json()
    assert r["transfer_log_id"] == r["transfer_id"]
    entry, = desk.history()["transfers"]
    assert entry["transfer_id"] == r["transfer_log_id"] and entry["target_space_name"] == "South desk"
    assert entry["category_count"] == 2 and entry["centroid_count"] == 4
    assert desk.history(desk.target)["items"][0]["id"] == r["transfer_id"]


@pytest.fixture
def distinct_transfer_times(monkeypatch: pytest.MonkeyPatch) -> None:
    # Equal timestamps legitimately sort by transfer ID. These cases assert chronology.
    clock = Mock(wraps=datetime)
    first = datetime(2026, 1, 1, tzinfo=timezone.utc)
    clock.now.side_effect = [first, first + timedelta(seconds=1)]
    monkeypatch.setattr("jm_hosted.scoring.transfer.datetime", clock)


@pytest.mark.parametrize("backend", ["desk", "db_desk"])
def test_history_pages_both_directions(request, backend, distinct_transfer_times):
    d = request.getfixturevalue(backend)
    first = d.apply().json()["transfer_id"]
    second = d.apply(overwrite=True).json()["transfer_id"]
    for sid, field, key, timestamp in (
        (d.donor, "transfers", "transfer_id", "transferred_at"),
        (d.target, "items", "id", "created_at"),
    ):
        for offset, expected in enumerate((second, first)):
            response = d.call("GET", f"/{sid}/transfer/history?limit=1&offset={offset}")
            assert response.status_code == 200
            data = response.json()
            item, = data[field]
            assert item[key] == expected and item[timestamp].endswith("Z")
            assert data["next_offset"] == (1 if offset == 0 else None)
            if field == "items":
                assert data["count"] == 2


def test_multiple_targets_newest_first(desk, distinct_transfer_times):
    desk.apply()
    second = desk.create("West")
    new = desk.apply(second).json()
    rows = desk.history()["transfers"]
    assert [r["target_space_id"] for r in rows] == [second, desk.target]
    assert rows[0]["transferred_at"] >= rows[1]["transferred_at"]
    assert rows[0]["transfer_id"] == new["transfer_log_id"]


@pytest.mark.parametrize("backend", ["desk", "db_desk"])
def test_deleted_target(request, backend):
    d = request.getfixturevalue(backend)
    d.apply()
    assert d.call("DELETE", "/" + d.target).status_code == 204
    row, = d.history()["transfers"]
    assert row["target_space_name"] == "(deleted)" and row["target_current_gate"] is None


def test_log_snapshot_and_overwrite_guard(db_desk, migrated_url):
    d = db_desk
    d.score(d.target)
    assert d.preview().json()["target"]["current_decision_count"] == 1
    assert d.apply().status_code == 409 and d.history()["transfers"] == []
    result = d.apply(overwrite=True)
    assert result.status_code == 200, result.text
    engine = create_engine(migrated_url)
    with engine.connect() as conn:
        row = conn.execute(select(transfer_log)).mappings().one()
        assert row["id"] == result.json()["transfer_log_id"]
        assert row["category_count"] == 2 and row["factor_coverage"] == {"severity": 4}
    engine.dispose()


@pytest.mark.parametrize("backend", ["desk","db_desk"])
def test_delayed_verification_uses_issued_count(request, backend):
    d = request.getfixturevalue(backend)
    receipts = [d.score(d.donor) for _ in range(35)]
    for receipt in receipts:
        d.verify(d.donor, receipt)
    assert d.preview().json()["estimated_shadow_decisions"] == 35


@pytest.mark.parametrize("backend", ["desk","db_desk"])
def test_full_transfer_and_independent_qualification(request, backend):
    d = request.getfixturevalue(backend)
    d.earn(100)
    p = d.preview().json()
    assert p["donor"]["transfer_ready"] and p["donor"]["verified_count"] == 100
    assert p["estimated_shadow_decisions"] == 20
    assert d.score(d.target)["action"] == "review"
    assert d.apply(overwrite=True).status_code == 200
    assert d.history()["transfers"][0]["target_current_gate"]["routine"] == "CLOSED"
    assert d.score(d.target)["action"] == "accept"
    d.earn(50, d.target)
    assert d.read(d.target)["transfer_ready"]
    assert d.history()["transfers"][0]["target_current_gate"] == {"routine":"OPEN","exception":"CLOSED"}


def test_040_backfills_legacy_transfers(db_desk, migrated_url):
    from alembic import command
    from alembic.config import Config
    d = db_desk
    d.earn(20)
    applied = d.apply().json()["transfer_id"]
    cfg = Config("alembic.ini")
    command.downgrade(cfg, "039_cohort_index")
    command.upgrade(cfg, "040_transfer_log")
    # The API reads the current schema; exercise the historical backfill on the way.
    command.upgrade(cfg, "head")
    row, = d.history()["transfers"]
    assert row["transfer_id"] == applied and row["factor_coverage"] == {"severity": 4}
    assert d.preview().json()["estimated_shadow_decisions"] == 20


def test_failed_log_write_rolls_back_transfer(db_desk, migrated_url):
    from sqlalchemy import text
    d = db_desk
    engine = create_engine(migrated_url)
    with engine.begin() as conn:
        conn.execute(text("""CREATE TRIGGER reject_log BEFORE INSERT ON transfer_log
                            BEGIN SELECT RAISE(ABORT, 'write failure'); END"""))
    # The hosted database error handler may either return 5xx or let TestClient
    # re-raise the database exception. In both cases the transaction must roll back.
    from sqlalchemy.exc import IntegrityError
    try:
        response = d.apply()
        assert response.status_code >= 500
    except IntegrityError:
        pass
    assert d.history()["transfers"] == [] and d.history(d.target)["items"] == []
    assert d.score(d.target)["action"] == "review"
    engine.dispose()


def test_both_app_mounts(desk, monkeypatch):
    from contextlib import closing
    from pathlib import Path
    from fastapi.testclient import TestClient

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from combined_app import app
    monkeypatch.setattr(app, "state", desk.client.app.state)
    # The desk fixture owns JM's lifespan. DLJ's production services are independent.
    with closing(TestClient(app, headers=desk.headers)) as combined:
        for client, prefix in [(desk.client, "/v1"), (combined, "/jm/v1")]:
            donor_url = f"{prefix}/spaces/{desk.donor}/transfer"
            target_url = f"{prefix}/spaces/{desk.target}/transfer"
            assert client.get(donor_url + "/readiness", headers=desk.headers).status_code == 200
            assert client.get(donor_url + "/preview", params={"target":desk.target}, headers=desk.headers).status_code == 200
            for action in ["validate", "apply"]:
                r = client.post(target_url + "/" + action, json={"donor_space_id":desk.donor}, headers=desk.headers)
                assert r.status_code == 200, r.text
            assert client.get(donor_url + "/history", headers=desk.headers).json()["transfers"]
            assert client.get(target_url, headers=desk.headers).json()["items"]


def test_mapped_apply_reports_target_factors(desk):
    other = desk.create("Mapped", factors=["risk"])
    r = desk.call("POST", f"/{other}/transfer/apply", {"donor_space_id":desk.donor,"mapping":{"factors":{"severity":"risk"}}})
    assert r.status_code == 200, r.text
    assert desk.history()["transfers"][0]["factor_coverage"] == {"risk":4}
