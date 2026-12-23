import asyncio
import json
import math
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, select

from jm_hosted.db.models import entity_memory, monthly_usage
from jm_hosted.entity_memory import EntityMemoryStore
from jm_hosted.entity_step_change import EntityStepChangeDetector
from tests.test_concurrency import PgSchema, pg_schema, _setup
from tests.p2_helpers import score_case
from tests.p3_helpers import space, tenant
from tests.test_signed_evidence import _body, _claims


@pytest.mark.parametrize("samples", [[], [0.4], [0.5]*49, [0.5]*50, [0.5]*100])
def test_stable_or_warming(samples: list[float]) -> None:
    assert not EntityStepChangeDetector().evaluate("a", samples).shifted


def test_mean_and_psi_independently_detect_shifts() -> None:
    mean = EntityStepChangeDetector(psi_threshold=100).evaluate("a", [0.4]*50 + [0.8]*50)
    assert mean.shifted and math.isfinite(mean.delta_sigma) and mean.delta_sigma > 2
    psi = EntityStepChangeDetector().evaluate("b", [0., 1.]*25 + [.5]*50)
    assert psi.shifted and psi.delta_sigma == 0 and psi.psi > .25


async def seed(store: EntityMemoryStore, sid: str, name: str, values: list[float]) -> None:
    for quality in values:
        await store.update(sid, name, quality)


def test_scan_filters_and_ranks(client, headers, created_space) -> None:
    client.app.state.fixture_plans = {"tenant-a": "pro"}
    memory = client.app.state.entity_memory
    for name, end in (("stable", .2), ("slight", .4), ("large", .9)):
        asyncio.run(seed(memory, created_space, name, [.2]*50+[end]*50))
    data = client.get(f"/v1/spaces/{created_space}/entities/alerts", headers=headers).json()
    assert [a["entity_id"] for a in data["alerts"]] == ["large", "slight"]


def test_durable_reset_and_log(db_client, migrated_url) -> None:
    tid, headers = tenant(db_client)
    sid = space(db_client, headers)
    engine = create_engine(migrated_url)
    with engine.begin() as conn:
        conn.execute(monthly_usage.update().where(monthly_usage.c.tenant_id == tid).values(plan="pro"))
    engine.dispose()
    memory = db_client.app.state.entity_memory
    asyncio.run(seed(memory, sid, "supplier", [.1,.5]))
    path = f"/v1/spaces/{sid}/entities/supplier"
    assert db_client.post(path+"/reset", headers=headers, json={"confirm":False}).status_code == 422
    assert db_client.post(path+"/reset", headers=headers, json={"confirm":True}).status_code == 200
    detail = db_client.get(path, headers=headers).json()
    assert detail["count"] == detail["offset"] == detail["shrinkage_weight"] == 0
    assert detail["trend"] == []
    engine = create_engine(migrated_url)
    with engine.connect() as conn:
        logs = conn.scalar(select(entity_memory.c.resets))
        assert logs
        log = logs[0]
        assert log["old_stats"]["sum_quality"] == pytest.approx(.6)
        assert log["reset_by"] and log["reset_at"]
    engine.dispose()
    assert asyncio.run(memory.update(sid, "supplier", .8)).count == 1


def test_verify_returns_shift_without_reset(client, headers, created_space, sample_score_input, monkeypatch) -> None:
    client.app.state.fixture_plans = {"tenant-a": "pro"}
    memory = client.app.state.entity_memory
    asyncio.run(seed(memory, created_space, "supplier", [.9]*50+[.1]*49))
    key = Ed25519PrivateKey.generate()
    policy = "show_rate_v1"
    monkeypatch.setenv("JM_EVIDENCE_PUBLIC_KEYS", json.dumps({"tenant-a":{policy:{"v1":key.public_key().public_bytes_raw().hex()}}}))
    receipt = score_case(client, created_space, headers, {**sample_score_input, "entity_id":"supplier"})
    claims = _claims("tenant-a", created_space, receipt, sample_score_input["reference"]["reference_id"], policy)
    claims.update(outcome_schema="quality_v1", outcome_quality=.1)
    body: dict[str, Any] = {**_body(key, claims), "outcome_quality":.1}
    response = client.post(f"/v1/spaces/{created_space}/verify",headers=headers,json=body)
    assert response.status_code == 200, response.text
    assert response.json()["entity_alert"]["shifted"]
    assert asyncio.run(memory.get_stats(created_space,"supplier")).count == 100


def test_concurrent_sql_reset_and_quality_update(db_client, migrated_url) -> None:
    _, headers = tenant(db_client)
    sid = space(db_client, headers)
    memory = db_client.app.state.entity_memory

    async def race() -> None:
        await memory.update(sid, "a", .25)
        await asyncio.gather(memory.reset(sid, "a", "expert"), memory.update(sid, "a", .75))

    asyncio.run(race())
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as conn:
            row = conn.execute(select(entity_memory).filter_by(space_id=sid, entity_id="a")).mappings().one()
            old = row["resets"][0]["old_stats"]
            assert old["count"] + row["count"] == 2
            assert old["sum_quality"] + row["sum_quality"] == 1.0
            assert len(row["qualities"]) == row["count"]
    finally:
        engine.dispose()


@pytest.mark.asyncio
async def test_postgres_reset_under_concurrent_updates(pg_schema: PgSchema, api_environment: None) -> None:
    store = pg_schema.store()
    try:
        _, (sid,) = await _setup(store)
        memory = EntityMemoryStore(store)
        await memory.update(sid, "supplier", .25)
        await asyncio.gather(memory.reset(sid, "supplier", "expert"),
                             *(memory.update(sid, "supplier", .75) for _ in range(5)))
        async with store.sessions() as session:
            row = (await session.execute(select(entity_memory).filter_by(
                space_id=str(sid), entity_id="supplier"))).mappings().one()
        old = row["resets"][0]["old_stats"]
        assert row["count"] + old["count"] == 6
        assert row["sum_quality"] + old["sum_quality"] == 4
        assert row["sum_quality_sq"] + old["sum_quality_sq"] == pytest.approx(.25**2 + 5*.75**2)
        assert row["qualities"] == [.75]*row["count"]
    finally:
        await store.close()


def test_nan_rejected_before_window_changes() -> None:
    memory = EntityMemoryStore({})
    with pytest.raises(ValueError):
        asyncio.run(memory.update("s","a",math.nan))
    assert asyncio.run(memory.get_stats("s","a")) is None
    with pytest.raises(ValueError):
        EntityStepChangeDetector().evaluate("a", [math.nan])
