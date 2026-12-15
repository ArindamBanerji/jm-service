"""Persistent-store contracts at the v3.3 management boundary."""
import asyncio
import json
import re
from typing import cast
from uuid import uuid4

import pytest
from fastapi import FastAPI

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update

from jm_hosted.routers.feedback import feedback_events
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.storage.seal_legacy import seal_legacy
from jm_hosted.feedback.engine import FeedbackEngine
from jm_hosted.storage.entity_snapshot import receipt_factors, seal_receipt_factors
from tests.p3_helpers import score, space, tenant


def test_feedback_config_patch_preserves_fields_and_requires_owned_space(db_client: TestClient) -> None:
    _, owner = tenant(db_client)
    _, other = tenant(db_client)
    sid = space(db_client, owner)
    url = f"/v1/spaces/{sid}/feedback/config"
    assert db_client.put(url, headers=owner, json={"explicit_weight": 0.8}).status_code == 200
    saved = db_client.put(url, headers=owner, json={"implicit_weight": 0.2})
    assert saved.status_code == 200
    assert saved.json()["explicit_weight"] == 0.8 and saved.json()["implicit_weight"] == 0.2
    assert db_client.put(url, headers=other, json={"enabled": True}).status_code == 404
    for suffix in ("feedback/stats", "regimes", "qualification"):
        assert db_client.get(f"/v1/spaces/{sid}/{suffix}", headers=other).status_code == 404


def test_management_mutations_require_privileged_role(db_client: TestClient) -> None:
    tid, owner = tenant(db_client)
    key = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"})
    assert key.status_code == 201
    scorer = {"Authorization": "Bearer " + key.json()["api_key"]}
    for path, body in [
        ("connectors/slack/sync", {}),
        ("dashboard/connectors/slack/sync", {}),
        ("connectors/resolution/candidates/example/resolve", {"decision": "accept"}),
        ("dashboard/merge/example/resolve", {"action": "merge"}),
        (f"dashboard/feedback/{uuid4()}/resolve", {"action": "confirm"}),
        (f"spaces/{uuid4()}/regimes/{uuid4()}/resolve", {"resolution": "acknowledged"}),
    ]:
        assert db_client.post("/v1/" + path, headers=scorer, json=body).status_code == 403, path


def test_persistent_entity_writes_enforce_space_and_retention(db_client: TestClient) -> None:
    owner_id, owner = tenant(db_client)
    restricted_id, restricted = tenant(db_client, zdr=True)
    foreign = space(db_client, restricted)
    cast(FastAPI, db_client.app).state.entity_feature_tenants.update([owner_id, restricted_id])
    item = {"entity_type": "person", "space_id": foreign, "state": {}}
    assert db_client.post("/v1/entities", headers=owner, json=item).status_code == 404
    batch = {"items": [{**item, "if_revision": 0, "external_id": str(uuid4())}]}
    assert db_client.post("/v1/entities/batch", headers=owner, json=batch).status_code == 404
    assert db_client.post("/v1/entities", headers=restricted, json=item).status_code == 403


def test_feedback_stats_survive_engine_recreation(db_client: TestClient, migrated_url: str) -> None:
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    base = f"/v1/spaces/{sid}/feedback"
    assert db_client.put(base + "/config", headers=owner, json={"enabled": True}).is_success
    issued = score(db_client, owner, sid)
    event = db_client.post(base + "/implicit", headers=owner, json={
        "receipt_id": issued["receipt_id"], "signal_type": "accepted"})
    assert event.status_code == 200, event.text
    engine = create_engine(migrated_url)
    try:
        with engine.begin() as conn:
            row = conn.execute(select(feedback_events)).mappings().one()
            original = open_sealed(row["context"], tid, f"feedback.context:{row['id']}")
            assert original["factors"] == [0.5]
            conn.execute(update(feedback_events).values(context=original))
        async def backfill() -> None:
            store = PostgresStore(migrated_url)
            try:
                assert await seal_legacy(store) == (0, 1)
                assert await seal_legacy(store) == (0, 0)
            finally:
                await store.engine.dispose()
        asyncio.run(backfill())
        with engine.connect() as conn:
            assert open_sealed(conn.scalar(select(feedback_events.c.context)),
                               tid, f"feedback.context:{row['id']}") == original
    finally:
        engine.dispose()
    cast(FastAPI, db_client.app).state.feedback_engine = FeedbackEngine()
    stats = db_client.get(base + "/stats", headers=owner)
    assert stats.is_success and stats.json()["implicit_count"] == stats.json()["total_events"] == 1


def test_entity_factor_envelope_preserves_legacy_and_binds_receipt() -> None:
    sealed = seal_receipt_factors([0.25], "tenant-a", "receipt-a")
    assert "0.25" not in str(sealed)
    assert receipt_factors(sealed, "tenant-a", "receipt-a") == [0.25]
    assert receipt_factors([0.25], "tenant-a", "receipt-a") == [0.25]
    assert receipt_factors(None, "tenant-a", "receipt-a") is None
    with pytest.raises(ValueError):
        receipt_factors(sealed, "tenant-b", "receipt-a")
    with pytest.raises(ValueError):
        receipt_factors(sealed, "tenant-a", "receipt-b")


def test_dashboard_shell_loads_before_auth_and_api_requires_bearer(db_client: TestClient) -> None:
    _, owner = tenant(db_client)
    shell = db_client.get("/jm/dashboard/")
    assert shell.status_code == 200
    script = re.search(r'src="(/jm/dashboard/assets/[^"]+\.js)"', shell.text)
    assert script is not None
    bundle = db_client.get(script[1])
    assert bundle.status_code == 200 and "/jm/v1/dashboard/" in bundle.text
    api = "/jm/v1/dashboard/connectors"
    assert db_client.get(api).status_code == 401
    assert db_client.get(api, headers=owner).status_code == 200


def test_sealed_value_authenticates_its_use_context(monkeypatch: pytest.MonkeyPatch) -> None:
    old_key = "a" * 32
    monkeypatch.setenv("ZDR_MASTER_KEY", old_key)
    state = seal({"value": "example"}, "tenant", "entity.state")
    monkeypatch.setenv("ZDR_MASTER_KEY", "b" * 32)
    monkeypatch.setenv("ZDR_PREVIOUS_KEYS", json.dumps({"1": old_key}))
    assert open_sealed(state, "tenant", "entity.state") == {"value": "example"}
    metadata = seal({}, "tenant", "entity.metadata")
    with pytest.raises(ValueError):
        open_sealed({**state, "ctx": metadata["ctx"]}, "tenant", "entity.metadata")
