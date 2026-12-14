"""Public API, SQL replay and PostgreSQL concurrency proofs for revision 029."""

from __future__ import annotations
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from fastapi import FastAPI
from typing import cast
from sqlalchemy import create_engine, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from jm_hosted.conservation import budget
from jm_hosted.conservation.schema import days, members, policy, receipt, space_days
from jm_hosted.db.models import api_keys, decisions, observations, spaces, tenants
from tests.p3_helpers import tenant, space

if not TYPE_CHECKING:
    from tests.test_concurrency import pg_schema


def uid() -> str:
    return str(uuid4())


def configure(
    client: TestClient, tid: str, owner: dict, sync_url: str, rate: str = "0.25"
) -> dict:
    db = create_engine(sync_url)
    try:
        with db.connect() as c:
            key = c.scalar(select(api_keys.c.id).filter_by(tenant_id=tid, role="owner"))
    finally:
        db.dispose()
    grant = client.put(
        f"/v1/tenants/{tid}/conservation-permissions/{key}",
        headers={**owner, "X-JM-Operator-Token": "test-operator"},
    )
    assert grant.status_code == 200, grant.text
    h = {**owner, "If-Revision": "0", "Idempotency-Key": uid()}
    body = dict(
        enabled=True,
        theta_min_aggregate=0,
        max_automation_rate=rate,
        gate_closure_policy="LIFO",
    )
    put = client.put(f"/v1/tenants/{tid}/conservation", headers=h, json=body)
    assert put.status_code == 200, put.text
    assert (
        client.put(f"/v1/tenants/{tid}/conservation", headers=h, json=body).json()
        == put.json()
    )
    assert (
        client.put(
            f"/v1/tenants/{tid}/conservation",
            headers={**h, "Idempotency-Key": uid()},
            json=body,
        ).status_code
        == 409
    )
    return h


@pytest.mark.parametrize(
    "fraction,authorized,issued,expected",
    [
        ("0", 0, 100, False),
        ("0.25", 0, 2, False),
        ("0.25", 0, 3, True),
        ("0.25", 5, 5, False),
        ("1", 0, 0, True),
        ("0.000001", 0, 999999, True),
    ],
)
def test_fixed_point(
    fraction: str, authorized: int, issued: int, expected: bool
) -> None:
    assert budget.fits(issued, authorized, budget.ppm(Decimal(fraction))) is expected


def test_calibration_and_empty_window() -> None:
    assert budget.pooled(0, 0, 0, 0) == (0, False)
    assert not budget.pooled(100, 19, 19, 0)[1]
    signal, passed = budget.pooled(100, 80, 70, 0)
    assert signal == pytest.approx(56) and passed
    assert not budget.pooled(100, 80, 70, 57)[1]
    with pytest.raises(ValueError):
        budget.ppm(Decimal("0.0000001"))


def test_policy_permissions_and_replay(
    db_client: TestClient, migrated_url: str
) -> None:
    tid, owner = tenant(db_client)
    other, foreign = tenant(db_client)
    url = f"/v1/tenants/{tid}/gate"
    assert db_client.get(url, headers=owner).status_code == 403
    configure(db_client, tid, owner, migrated_url)
    assert db_client.get(url, headers=foreign).status_code == 404
    state = db_client.get(url, headers=owner).json()
    assert state["policy_revision"] == 1 and state["automation_rate"] is None
    assert state["I"] == state["V"] == state["C"] == 0


@pytest.mark.parametrize("zdr", [False, True])
def test_live_issuance_replay_and_factor_retention(
    db_client: TestClient, migrated_url: str, zdr: bool
) -> None:
    tid, owner = tenant(db_client, zdr=zdr)
    sid = space(db_client, owner)
    configure(db_client, tid, owner, migrated_url)
    h = {**owner, "Idempotency-Key": uid()}
    body = {
        "category": "routine",
        "reference": {"reference_id": "sample"},
        "factors": {"age": 0.5},
    }
    url = f"/v1/spaces/{sid}/score"
    first = db_client.post(url, headers=h, json=body)
    assert first.status_code == 201, first.text
    assert db_client.post(url, headers=h, json=body).json() == first.json()
    assert (
        db_client.post(
            url, headers=h, json={**body, "factors": {"age": 0.6}}
        ).status_code
        == 409
    )
    state = db_client.get(f"/v1/tenants/{tid}/gate", headers=owner).json()
    assert (state["I"], state["issued"], state["act_authorized"]) == (1, 1, 0)
    db = create_engine(migrated_url)
    try:
        with db.connect() as c:
            assert (
                c.scalar(select(decisions.c.factors).where(decisions.c.space_id == sid))
                is None
            ) == zdr
        # Prior-day mature evidence opens the local gate but grants no current-day authorizations.
        stamp = datetime.now(timezone.utc) - timedelta(days=1)
        seed = [
            dict(
                decision_row(tid, sid, stamp, "PROPOSE"),
                tenant_zdr=zdr,
            )
            for _ in range(96)
        ]
        with db.begin() as c:
            if zdr:
                # Omit the JSON column to produce SQL NULL, as the serving path does.
                for row in seed:
                    del row["factors"]
            c.execute(insert(decisions), seed)
            c.execute(
                insert(observations),
                [
                    dict(
                        id=uid(),
                        receipt_id=row["receipt_id"],
                        evidence_id="prior",
                        evidence_hash="hash",
                        observed_at=stamp,
                        verified_at=stamp,
                        oracle_version="fixture",
                        verdict="CONFIRM",
                        executed_action="do",
                        resolved_action="do",
                        response={},
                    )
                    for row in seed
                ],
            )
        settings = cast(FastAPI, db_client.app).state.settings
        no_allowlist = db_client.post(
            url, headers={**owner, "Idempotency-Key": uid()}, json=body
        )
        assert (
            no_allowlist.status_code == 201 and no_allowlist.json()["tier"] == "PROPOSE"
        )
        cast(FastAPI, db_client.app).state.settings = settings.model_copy(
            update={"jm_v3_act_spaces": {sid}}
        )
        grants = []
        for _ in range(2):
            headers = {**owner, "Idempotency-Key": uid()}
            issued = db_client.post(url, headers=headers, json=body)
            assert issued.status_code == 201, issued.text
            assert (
                db_client.post(url, headers=headers, json=body).json() == issued.json()
            )
            grants.append(issued.json()["tier"])
        assert grants == ["PROPOSE", "ACT"]
        totals = db_client.get(f"/v1/tenants/{tid}/gate", headers=owner).json()
        assert (totals["issued"], totals["act_authorized"]) == (4, 1)
    finally:
        db.dispose()


def test_weighted_snapshot_report(db_client: TestClient, migrated_url: str) -> None:
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    configure(db_client, tid, owner, migrated_url)
    now = datetime.now(timezone.utc)
    db = create_engine(migrated_url)
    try:
        with db.begin() as c:
            source = dict(
                c.execute(select(spaces).where(spaces.c.id == sid)).mappings().one()
            )
            for name, n, a in (("second", 98, 0), ("empty", 0, 0)):
                copy = {**source, "name": name, "id": uid()}
                c.execute(insert(spaces).values(**copy))
                if n:
                    c.execute(
                        insert(space_days).values(
                            tenant_id=tid,
                            space_id=copy["id"],
                            utc_day=now.date(),
                            issued=n,
                            act_authorized=a,
                        )
                    )
            c.execute(
                insert(space_days).values(
                    tenant_id=tid,
                    space_id=sid,
                    utc_day=now.date(),
                    issued=2,
                    act_authorized=2,
                )
            )
            c.execute(
                insert(days).values(
                    tenant_id=tid, utc_day=now.date(), issued=100, act_authorized=2
                )
            )
        url = f"/v1/tenants/{tid}/automation-report"
        page = db_client.get(url, headers=owner, params={"limit": 1}).json()
        assert page["tenant_totals"]["automation_rate"] == 0.02
        assert page["items"][0]["space_id"] == sid and page["items"][0]["near_ceiling"]
        rest = db_client.get(
            url, headers=owner, params={"cursor": page["next_cursor"]}
        ).json()
        assert [r["automation_rate"] for r in rest["items"]] == [0, None]
    finally:
        db.dispose()


def test_ranked_stable_ties() -> None:
    base = dict(
        opened_seq=5,
        space_id="a",
        category="c",
        partition="global",
        epoch=0,
        verified=80,
        confirmed=80,
    )
    weak = dict(base, confirmed=70, space_id="b")
    newest = dict(base, opened_seq=8, space_id="c")
    for mode, first in (("LIFO", newest), ("LOWEST_ACCURACY", weak)):
        assert (
            sorted([base, weak, newest], key=lambda m: budget.ranking(m, mode))[0]
            == first
        )
    assert budget.ranking(base, "LIFO") < budget.ranking(
        dict(base, space_id="z"), "LIFO"
    )


@pytest.mark.parametrize("mode,vetoed", [("LIFO", "new"), ("LOWEST_ACCURACY", "weak")])
def test_persisted_closure_and_reopening(
    db_client: TestClient, migrated_url: str, mode: str, vetoed: str
) -> None:
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    configure(db_client, tid, owner, migrated_url)
    store = cast(FastAPI, db_client.app).state.store
    now = datetime.now(timezone.utc)

    async def exercise() -> None:
        async with store.sessions.begin() as s:
            await s.execute(
                update(policy)
                .filter_by(tenant_id=tid)
                .values(
                    closure=mode,
                    issued_window=200,
                    verified=200,
                    confirmed=196,
                    rate_ppm=250000,
                )
            )
            for part, confirmed, seq in (
                ("weak", 96, 1),
                ("new", 100, 2),
                ("cold", 0, 0),
            ):
                await s.execute(
                    insert(members).values(
                        tenant_id=tid,
                        space_id=sid,
                        category="routine",
                        partition=part,
                        epoch=0,
                        issued=100 if confirmed else 0,
                        verified=100 if confirmed else 0,
                        confirmed=confirmed,
                        demand=40 if confirmed else 0,
                        locally_open=bool(confirmed),
                        opened_seq=seq,
                    )
                )

            async def reasons() -> dict:
                return dict(
                    (
                        await s.execute(
                            select(members.c.partition, members.c.reason).where(
                                members.c.tenant_id == tid
                            )
                        )
                    )
                    .tuples()
                    .all()
                )

            await budget.evaluate(s, tid, now, force=True)
            result = await reasons()
            assert (
                result[vetoed] == "ranked_closure" and result["cold"] == "local_closed"
            )
            assert sum(v == "ranked_closure" for v in result.values()) == 1
            await s.execute(
                update(policy).filter_by(tenant_id=tid).values(rate_ppm=500000)
            )
            await s.execute(
                insert(days).values(
                    tenant_id=tid, utc_day=now.date(), issued=10, act_authorized=10
                )
            )
            await budget.evaluate(s, tid, now + timedelta(minutes=1))
            assert (await reasons())[vetoed] == "ranked_closure"
            await s.execute(
                update(days)
                .filter_by(tenant_id=tid, utc_day=now.date())
                .values(issued=30)
            )
            await budget.evaluate(s, tid, now + timedelta(minutes=2))
            assert (await reasons())[vetoed] == "ranked_closure"
            await budget.evaluate(s, tid, now + timedelta(minutes=3))
            assert (await reasons()) == {
                "cold": "local_closed",
                "new": None,
                "weak": None,
            }

    asyncio.run(exercise())


def decision_row(tenant_id: str, space_id: str, at: datetime, tier: str) -> dict:
    return dict(
        receipt_id=uid(),
        tenant_id=tenant_id,
        space_id=space_id,
        request_key=uid(),
        request_hash="hash",
        mac_key_version=1,
        reference_id="test",
        reference_tags=[],
        category="routine",
        factors=[0.5],
        tenant_zdr=False,
        action="do",
        cold_action="do",
        score_response={"tier": tier},
        revision=0,
        scored_at=at,
    )


@pytest.mark.asyncio
async def test_pg_budget_race_and_day_rollover(pg_schema: Any) -> None:
    store = pg_schema.store()
    sessions = store.sessions
    tid, sid = uid(), uid()
    at = datetime.now(timezone.utc)
    try:
        async with sessions.begin() as s:
            await s.execute(insert(tenants).values(id=tid, email=tid + "@test.local"))
            await s.execute(
                insert(spaces).values(
                    tenant_id=tid,
                    id=sid,
                    name="pilot",
                    config={},
                    shape=[1, 1, 1],
                    tensor=[0.5],
                    tensor_cold=[0.5],
                    engine_version="test",
                )
            )
            await budget.locked(s, tid)
            await s.execute(
                update(policy)
                .filter_by(tenant_id=tid)
                .values(enabled=True, rate_ppm=250000)
            )
            seed = [
                decision_row(tid, sid, at - timedelta(minutes=2), "PROPOSE")
                for _ in range(96)
            ]
            await s.execute(insert(decisions), seed)
            await s.execute(
                insert(observations),
                [
                    dict(
                        id=uid(),
                        receipt_id=d["receipt_id"],
                        evidence_id="final",
                        evidence_hash="hash",
                        observed_at=at,
                        verified_at=at,
                        oracle_version="1",
                        verdict="CONFIRM",
                        executed_action="do",
                        resolved_action="do",
                        response={},
                    )
                    for d in seed
                ],
            )
            await budget.refresh(s, tid, sid, "routine")

        async def issue(stamp: datetime) -> str:
            async with sessions.begin() as s:
                d = decision_row(tid, sid, stamp, "ACT")
                # Same order as live: acquire the tenant tail before inserting the receipt.
                await budget.locked(s, tid)
                await s.execute(insert(decisions).values(**d))
                tier = await budget.charge(s, tid, sid, d["receipt_id"], stamp)
                assert tier == await budget.charge(s, tid, sid, d["receipt_id"], stamp)
                return tier

        issued = await asyncio.gather(*(issue(at) for _ in range(12)))
        assert issued.count("ACT") == 3
        assert await issue(at + timedelta(days=1)) == "PROPOSE"
        async with sessions.begin() as s:
            summary = (
                (
                    await s.execute(
                        select(days).filter_by(tenant_id=tid, utc_day=at.date())
                    )
                )
                .mappings()
                .one()
            )
            assert (summary["issued"], summary["act_authorized"]) == (12, 3)
            await s.execute(update(policy).filter_by(tenant_id=tid).values(rate_ppm=0))
        assert await issue(at) == "PROPOSE"
    finally:
        await store.engine.dispose()
