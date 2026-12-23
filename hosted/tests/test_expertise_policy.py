"""Run the same policy contract against fixture memory and migrated storage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import count
from pathlib import Path
from typing import Any, cast
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from jm_hosted.scoring.oracle import TrustedEvidence
from tests.ops_helpers import set_plan
from tests.p3_helpers import tenant


_evidence = count(1)


@dataclass
class Desk:
    client: TestClient
    tenant: str
    headers: dict[str, str]
    sid: str
    key: str
    eid: str
    url: str | None

    @property
    def base(self) -> str:
        return "/v1/spaces/" + self.sid

    @property
    def state(self) -> Any:
        return cast(Any, self.client.app).state

    def policy(
        self, rev: int = 0, t: int = 10, keys: list[str] | None = None
    ) -> dict[str, Any]:
        response = self.client.put(
            self.base + "/expertise/policy",
            headers=self.headers,
            json=dict(
                enabled=True,
                revision=rev,
                graduation_threshold=t,
                trusted_key_ids=[self.key] if keys is None else keys,
            ),
        )
        assert response.status_code == 200, response.text
        return cast(dict[str, Any], response.json())

    def eligibility(self) -> dict[str, Any]:
        response = self.client.get(
            self.base + "/expertise/eligibility/" + self.eid, headers=self.headers
        )
        assert response.status_code == 200, response.text
        return cast(dict[str, Any], response.json())

    def score(self, agent: str | None = None, value: float = 0.3) -> dict[str, Any]:
        data: dict[str, Any] = dict(
            reference=dict(reference_id="case"),
            factors=dict(risk=value),
            category="claims",
            entity_id=self.eid,
        )
        if agent:
            data["agent_id"] = agent
        res = self.client.post(
            self.base + "/score",
            headers={**self.headers, "Idempotency-Key": str(uuid4())},
            json=data,
        )
        assert res.status_code == 201, res.text
        return cast(dict[str, Any], res.json())

    def final(
        self,
        receipt: dict[str, Any],
        *,
        pending: bool = False,
        evidence: str | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        if pending:
            key = (self.tenant, UUID(receipt["receipt_id"]), "pending")
            self.state.evidence[key] = TrustedEvidence(
                self.tenant, key[1], "case", "pending", now, "pending", None
            )
        body = dict(
            receipt_id=receipt["receipt_id"],
            evidence_id="pending"
            if pending
            else (evidence or "final-" + f"{next(_evidence):06d}"),
            observed_at=now.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            executed_action=receipt["action"],
        )
        res = self.client.post(self.base + "/verify", headers=self.headers, json=body)
        assert res.status_code == 200, res.text
        return body


@pytest.fixture(name="desk", params=["memory", "db"])
def expertise_desk(request: pytest.FixtureRequest) -> Desk:
    if request.param == "db":
        c = request.getfixturevalue("db_client")
        tid, headers = tenant(c)
        url = request.getfixturevalue("migrated_url")
        engine = create_engine(url)
        with engine.connect() as conn:
            key = str(
                conn.execute(
                    text("SELECT id FROM api_keys WHERE tenant_id=:t"), {"t": tid}
                ).scalar_one()
            )
        engine.dispose()
    else:
        c = request.getfixturevalue("client")
        tid, headers, url = "tenant-a", {"X-API-Key": "demo-owner-a"}, None
        key = str(uuid5(NAMESPACE_URL, "jm-fixture-owner:" + tid))
    set_plan(c, tid, "pro")
    c.app.state.entity_feature_tenants.add(tid)
    space = c.post(
        "/v1/spaces",
        headers=headers,
        json=dict(
            name="expertise",
            categories=["claims"],
            actions=["allow", "hold"],
            factors=["risk"],
            prior=[0.0, 1.0],
            oracle_policy="fixture",
        ),
    )
    assert space.status_code == 201, space.text
    sid = space.json()["id"]
    entity = c.post(
        "/v1/entities",
        headers=headers,
        json=dict(space_id=sid, entity_type="person", display_name="Subject"),
    )
    assert entity.status_code == 201, entity.text
    return Desk(c, tid, headers, sid, key, entity.json()["id"], url)


def test_policy_off_preserves_existing_score(desk: Desk) -> None:
    assert (
        desk.client.get(desk.base + "/expertise/policy", headers=desk.headers).json()[
            "enabled"
        ]
        is False
    )
    receipt = desk.score()
    assert receipt["tier"] == "SHADOW" and receipt["ranked"][0][
        "distance"
    ] == pytest.approx(0.09)
    assert (
        desk.client.get(
            desk.base + "/expertise/demand", headers=desk.headers
        ).status_code
        == 404
    )


def test_owner_can_version_policy(desk: Desk) -> None:
    assert desk.policy()["revision"] == 1
    assert desk.policy(1, 5)["revision"] == 2


def test_verifier_cannot_set_primary_source(db_client: TestClient) -> None:
    tid, headers = tenant(db_client)
    set_plan(db_client, tid, "pro")
    from tests.p3_helpers import space

    sid = space(db_client, headers)
    response = db_client.post(
        f"/v1/tenants/{tid}/keys", headers=headers, json={"role": "verifier"}
    )
    assert response.status_code == 201, response.text
    key = response.json()["api_key"]
    denied = db_client.put(
        f"/v1/spaces/{sid}/expertise/policy",
        headers={"Authorization": "Bearer " + key},
        json={"enabled": True},
    )
    assert denied.status_code == 403


def test_threshold_must_be_integer_5_to_50(desk: Desk) -> None:
    for invalid in (4, 51, 5.5, True, "10"):
        assert (
            desk.client.put(
                desk.base + "/expertise/policy",
                headers=desk.headers,
                json={"graduation_threshold": invalid},
            ).status_code
            == 422
        )


def test_stale_policy_revision_conflicts(desk: Desk) -> None:
    desk.policy()
    assert (
        desk.client.put(
            desk.base + "/expertise/policy", headers=desk.headers, json={"revision": 0}
        ).status_code
        == 409
    )


def test_registered_zero_history_is_cold(desk: Desk) -> None:
    desk.policy()
    assert desk.eligibility() == dict(
        entity_id=desk.eid,
        is_cold=True,
        graduated=False,
        qualifying_count=0,
        state="cold",
    )


def test_duplicate_final_counts_once(desk: Desk) -> None:
    desk.policy()
    body = desk.final(desk.score(), evidence="same-evidence")
    assert (
        desk.client.post(
            desk.base + "/verify", headers=desk.headers, json=body
        ).status_code
        == 200
    )
    desk.final(desk.score(), evidence="same-evidence")
    assert desk.eligibility()["qualifying_count"] == 1


def test_no_label_and_untrusted_sources_excluded(desk: Desk) -> None:
    desk.policy(keys=[])
    desk.final(desk.score())
    desk.policy(1)
    desk.final(desk.score(), pending=True)
    assert desk.eligibility()["qualifying_count"] == 0 and desk.eligibility()["is_cold"]


def test_unresolved_legacy_history_abstains(desk: Desk) -> None:
    desk.final(desk.score())
    desk.policy()
    assert (
        desk.eligibility()["state"] == "history_unknown"
        and not desk.eligibility()["is_cold"]
    )


def test_same_entity_other_space_is_isolated(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace
    from jm_hosted.billing.tiers import TIERS
    from tests.p3_helpers import space

    monkeypatch.setitem(TIERS, "free", TIERS["pro"])
    other = replace(desk, sid=space(desk.client, desk.headers))
    other.policy()
    desk.policy()
    response = desk.client.get(
        other.base + "/expertise/eligibility/" + desk.eid, headers=desk.headers
    )
    assert response.status_code == 404


def test_tenth_final_latches_established(desk: Desk) -> None:
    desk.policy()
    for _ in range(9):
        desk.final(desk.score())
    assert desk.eligibility()["is_cold"]
    desk.final(desk.score())
    assert desk.eligibility()["state"] == "established"

    def gate() -> dict[str, Any]:
        res = desk.client.get(desk.base + "/gate", headers=desk.headers)
        assert res.status_code == 200
        return dict(res.json()["categories"][0])

    assert gate()["status"] == "CLOSED"
    for _ in range(10):
        desk.final(desk.score())
    desk.score()
    opened = gate()
    assert (opened["status"], opened["verified"]) == ("OPEN", 20)
    assert opened["alpha"] == pytest.approx(20 / 21)
    assert opened["signal"] == pytest.approx(19.047619)
    assert opened["theta"] == pytest.approx(1.235325)


def test_raising_threshold_keeps_latch(desk: Desk) -> None:
    desk.policy()
    for _ in range(5):
        desk.final(desk.score())
    desk.policy(1, 5)
    desk.policy(2, 50)
    assert desk.eligibility()["graduated"] and not desk.eligibility()["is_cold"]


def test_fresh_migration_and_erasure_clear_state(desk: Desk) -> None:
    desk.policy(t=5)
    for _ in range(5):
        desk.final(desk.score())
    assert (
        desk.client.delete("/v1/entities/" + desk.eid, headers=desk.headers).status_code
        == 204
    )
    assert (
        desk.client.get(
            desk.base + "/expertise/eligibility/" + desk.eid, headers=desk.headers
        ).status_code
        == 404
    )
    if desk.url:
        root = Path(__file__).resolve().parents[1]
        config = Config(str(root / "alembic.ini"))
        config.set_main_option("script_location", str(root / "migrations"))
        command.downgrade(config, "043_scorer_type")
        command.upgrade(config, "head")


def test_concurrent_policy_edits_use_one_revision(desk: Desk) -> None:
    from concurrent.futures import ThreadPoolExecutor

    def edit(value: int) -> int:
        return desk.client.put(
            desk.base + "/expertise/policy",
            headers=desk.headers,
            json={"enabled": True, "graduation_threshold": value, "revision": 0},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, [5, 50])) == [200, 409]


def test_pilot_read_roles_and_zero_retention(db_client: TestClient) -> None:
    from tests.p3_helpers import space

    tid, owner = tenant(db_client)
    set_plan(db_client, tid, "pro")
    state = cast(Any, db_client.app).state
    state.entity_feature_tenants.add(tid)
    base = "/v1/spaces/" + space(db_client, owner) + "/expertise"
    assert (
        db_client.put(
            base + "/policy", headers=owner, json={"enabled": True}
        ).status_code
        == 200
    )
    for role, expected in [("verifier", 200), ("scorer", 403)]:
        key = db_client.post(
            f"/v1/tenants/{tid}/keys", headers=owner, json={"role": role}
        )
        assert key.status_code == 201
        headers = {"Authorization": "Bearer " + key.json()["api_key"]}
        assert db_client.get(base + "/demand", headers=headers).status_code == expected
        assert db_client.get(base + "/policy", headers=headers).status_code == 403
    private, headers = tenant(db_client, zdr=True)
    set_plan(db_client, private, "pro")
    state.entity_feature_tenants.add(private)
    url = "/v1/spaces/" + space(db_client, headers) + "/expertise/policy"
    assert (
        db_client.put(url, headers=headers, json={"enabled": True}).status_code == 403
    )
