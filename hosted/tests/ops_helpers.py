"""Paid-plan fixtures use the same operator control as hosted provisioning."""
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, select
from jm_hosted.db.models import decisions

from tests.p3_helpers import tenant


def account(client: TestClient, plan: str, *, zdr: bool = False) -> tuple[str, dict[str, str]]:
    tid, headers = tenant(client, zdr=zdr)
    if plan != "free":
        set_plan(client, tid, plan)
    return tid, headers


def set_plan(client: TestClient, tid: str, plan: str) -> None:
    assert isinstance(client.app, FastAPI)
    if client.app.state.store is None:
        plans = getattr(client.app.state, "fixture_plans", {})
        client.app.state.fixture_plans = {**plans, tid: plan}
    else:
        response = client.post("/v1/admin/set-tier", headers={"Authorization": "Bearer test-operator"},
                               json={"tenant_id": tid, "plan": plan})
        assert response.status_code == 200, response.text


def seed_decisions(url: str, receipt: str, count: int) -> None:
    """Clone a genuinely issued row to seed volume without bypassing query scope."""
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            source = connection.execute(select(decisions).filter_by(receipt_id=receipt)).mappings().one()
            rows = []
            for i in range(1, count + 1):
                rid = str(UUID(int=i))
                rows.append({**source, "receipt_id": rid, "request_key": rid, "entity_memory_id": f"subject-{i}",
                             "score_response": {**source["score_response"], "receipt_id": rid}})
            connection.execute(insert(decisions), rows)
    finally:
        engine.dispose()
