"""Regressions for the B0 score and pool findings."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select

from jm_hosted.db.models import monthly_usage
from jm_hosted.storage.postgres import PostgresStore
from tests.p3_helpers import space, tenant


def _payload(reference: str) -> dict[str, object]:
    return {"reference": {"reference_id": reference}, "category": "routine",
            "factors": {"age": 0.5}}


def test_scores_and_replay_after_missing_month_row(db_client: TestClient, migrated_url: str) -> None:
    tenant_id, owner = tenant(db_client)
    space_id = space(db_client, owner)
    month = datetime.now(timezone.utc).date().replace(day=1)
    engine = create_engine(migrated_url)
    try:
        with engine.begin() as connection:
            connection.execute(delete(monthly_usage).where(monthly_usage.c.tenant_id == tenant_id,
                monthly_usage.c.month == month))
        key = str(uuid4())
        url = f"/v1/spaces/{space_id}/score"
        first = db_client.post(url, headers={**owner, "Idempotency-Key": key}, json=_payload("first"))
        assert first.status_code == 201, first.text
        replay = db_client.post(url, headers={**owner, "Idempotency-Key": key}, json=_payload("first"))
        assert replay.status_code == 200 and replay.json() == first.json()
        conflict = db_client.post(url, headers={**owner, "Idempotency-Key": key}, json=_payload("other"))
        assert conflict.status_code == 409
        second = db_client.post(url, headers={**owner, "Idempotency-Key": str(uuid4())},
                                json=_payload("second"))
        assert second.status_code == 201 and second.json()["receipt_id"] != first.json()["receipt_id"]
        with engine.connect() as connection:
            usage = connection.execute(select(monthly_usage.c.scored).where(
                monthly_usage.c.tenant_id == tenant_id, monthly_usage.c.month == month)).scalar_one()
        assert usage == 2
    finally:
        engine.dispose()


def test_postgres_pool_capacity_is_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_POOL_SIZE", raising=False)
    default_store = PostgresStore("postgresql://user:password@localhost/jm")
    assert default_store.engine.pool.size() == 20  # type: ignore[attr-defined]
    assert default_store.engine.pool._max_overflow == 5  # type: ignore[attr-defined]
    monkeypatch.setenv("DATABASE_POOL_SIZE", "23")
    store = PostgresStore("postgresql://user:password@localhost/jm")
    assert store.engine.pool.size() == 23  # type: ignore[attr-defined]
    monkeypatch.setenv("DATABASE_POOL_SIZE", "0")
    with pytest.raises(ValueError, match="DATABASE_POOL_SIZE"):
        PostgresStore("postgresql://user:password@localhost/jm")
