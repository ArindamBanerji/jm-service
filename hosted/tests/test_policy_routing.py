"""Exercise policy selection through the hosted API and a migrated database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, update

from jm_hosted.db.models import monthly_usage, spaces
from tests.ops_helpers import account
from tests.p3_helpers import tenant
from tests.test_concurrency import pg_schema  # noqa: F401

BASE = "/v1/spaces"
CUT = "2027-01-01"
OLD = "2026-12-31"


def config(name, start=None, end=None):
    return {"name": name, "effective_from": start, "effective_until": end,
            "categories": ["routine"], "actions": ["do", "wait"], "factors": ["age"],
            "oracle_policy": "fixture"}


@pytest.fixture
def api(db_client, migrated_url):
    owner, headers = tenant(db_client)
    engine = create_engine(migrated_url)
    with engine.begin() as connection:
        connection.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == owner).values(plan="pro"))
    engine.dispose()
    return db_client, headers


def create(api, name, start=None, end=None):
    client, headers = api
    result = client.post(BASE, json=config(name, start, end), headers=headers)
    assert result.status_code == 201, result.text
    return result.json()


def route(api, day):
    return api[0].get(BASE + "/route", params={"as_of": day}, headers=api[1])


def score(api, day, path="/v1/score", **extra):
    body = {"category": "routine", "reference": {"reference_id": "case-policy"}, "factors": {"age": 0.7}, **extra}
    if day is not None:
        body["as_of"] = day
    return api[0].post(path, headers={**api[1], "Idempotency-Key": str(uuid4())}, json=body)


def verify(api, sid, receipt):
    return api[0].post(f"{BASE}/{sid}/verify", headers=api[1], json={
        "receipt_id": receipt["receipt_id"], "executed_action": receipt["action"],
        "evidence_id": "policy-observation", "observed_at": datetime.now(timezone.utc).isoformat()})


@pytest.mark.parametrize("start,end", [(OLD, CUT), (CUT, None), (None, CUT), (None, None)])
def test_create_dates(api, start, end):
    space = create(api, "policy", start, end)
    assert (space["config"]["effective_from"], space["config"]["effective_until"]) == (start, end)


@pytest.mark.parametrize("start,end", [(CUT, OLD), (OLD, OLD), ("not-a-date", CUT)])
def test_invalid_dates(api, start, end):
    assert api[0].post(BASE, json=config("policy", start, end), headers=api[1]).status_code == 422


@pytest.mark.parametrize("first,second", [
    ((None, CUT), (CUT, None)), ((None, OLD), (CUT, None)), ((OLD, CUT), ("2028-01-01", None))])
def test_disjoint(api, first, second):
    create(api, "old", *first)
    create(api, "new", *second)


@pytest.mark.parametrize("first,second", [
    ((OLD, CUT), (None, CUT)), ((None, CUT), (OLD, None)), ((OLD, CUT), (OLD, None)),
    ((OLD, CUT), (OLD, CUT)), ((OLD, None), (CUT, None)), ((None, CUT), (None, OLD))])
def test_overlap(api, first, second):
    old = create(api, "old", *first)
    result = api[0].post(BASE, headers=api[1], json=config("new", *second))
    assert result.status_code == 409
    attempt, existing = result.json()["detail"]["space_ids"]
    assert UUID(attempt) != UUID(existing) and existing == old["id"]


def test_update_dates(api):
    old = create(api, "old")
    path = BASE + "/" + old["id"]
    patches: list[dict[str, str | None]] = [{"effective_until": CUT}, {"effective_from": OLD}, {"effective_from": None}]
    for patch in patches:
        result = api[0].patch(path, json=patch, headers=api[1])
        assert result.status_code == 200
        assert result.json()["config"].items() >= patch.items()
    assert route(api, CUT).status_code == 404


@pytest.mark.parametrize("patch,status", [({"effective_until": "2028-01-01"}, 409), ({"effective_from": CUT}, 422)])
def test_failed_patch_preserves_dates(api, patch, status):
    old = create(api, "old", None, CUT)
    create(api, "new", CUT)
    assert api[0].patch(BASE + "/" + old["id"], json=patch, headers=api[1]).status_code == status
    assert route(api, OLD).json()["id"] == old["id"]


def test_cross_tenant(api):
    other = account(api[0], "starter")[1]
    first = create(api, "policy", CUT)
    second = create((api[0], other), "policy", CUT)
    assert route(api, CUT).json()["id"] == first["id"]
    assert route((api[0], other), CUT).json()["id"] == second["id"]


def test_concurrent_create(api):
    def post(name):
        return api[0].post(BASE, json=config(name, OLD, CUT), headers=api[1]).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(post, ["east", "west"])) == [201, 409]


@pytest.mark.parametrize("day,key", [("1900-01-01", "old"), (OLD, "old"), (CUT, "new"), ("2099-12-31", "new")])
def test_route(api, day, key):
    create(api, "old", None, CUT)
    create(api, "new", CUT)
    result = route(api, day)
    assert result.status_code == 200, result.text
    assert result.json()["config"]["name"] == key
    assert result.json()["gate"]["categories"][0]["status"] == "CLOSED"


def test_gap_and_deleted_space(api):
    old = create(api, "old", None, OLD)
    create(api, "new", CUT)
    assert route(api, OLD).status_code == 404
    assert api[0].delete(BASE + "/" + old["id"], headers=api[1]).status_code == 204
    assert route(api, "2020-01-01").status_code == 404


def test_legacy(api):
    create(api, "legacy")
    assert route(api, OLD).status_code == 404


@pytest.mark.parametrize("ambiguous", [True, False])
def test_grandfathered_overlap(api, migrated_url, ambiguous):
    first = create(api, "legacy", None, CUT)
    second = create(api, "dated", CUT)
    engine = create_engine(migrated_url)
    with engine.begin() as conn:
        for row in ([first, second] if ambiguous else [first]):
            conn.execute(update(spaces).where(spaces.c.id == row["id"]).values(
                effective_from=None, effective_until=None))
    engine.dispose()
    result = route(api, CUT)
    if ambiguous:
        assert result.status_code == 404
    else:
        assert result.json()["id"] == second["id"]


@pytest.mark.parametrize("day,status", [(None, 422), ("invalid", 422), (OLD, 404), (CUT, 201)])
def test_routed_score(api, day, status):
    new = create(api, "new", CUT)
    result = score(api, day)
    assert result.status_code == status, result.text
    if status == 201:
        receipt = result.json()
        assert UUID(receipt["receipt_id"])
        assert (receipt["routed_space_id"], receipt["routed_space_name"]) == (new["id"], "new")
        assert verify(api, new["id"], receipt).status_code == 200


def test_list_filter_before_pagination(api):
    create(api, "old", None, CUT)
    new = create(api, "new", CUT)
    client, headers = api
    page = client.get(BASE, params={"as_of": CUT, "limit": 1}, headers=headers).json()
    assert [r["id"] for r in page["items"]] == [new["id"]] and page["next_cursor"] is None
    assert len(client.get(BASE, headers=headers).json()["items"]) == 2


def test_explicit_ignores_date(api):
    old = create(api, "old", None, CUT)
    result = score(api, CUT, path=BASE + "/" + old["id"] + "/score")
    assert result.status_code == 201 and "routed_space_id" not in result.json()


def test_gate_independence(api):
    old = create(api, "old", None, CUT)
    for _ in range(50):
        issued = score(api, OLD)
        assert issued.status_code == 201, issued.text
        observation = verify(api, old["id"], issued.json())
        assert observation.status_code == 200, observation.text
    old_gate = route(api, OLD).json()["gate"]
    assert (old_gate["categories"][0]["status"], old_gate["categories"][0]["verified"]) == ("OPEN", 50)
    new = create(api, "new", CUT)
    assert route(api, CUT).json()["gate"]["categories"][0]["verified"] == 0
    receipt = score(api, CUT).json()
    assert receipt["routed_space_id"] == new["id"] and receipt["tier"] == "SHADOW"
    assert verify(api, new["id"], receipt).status_code == 200
    new_gate = route(api, CUT).json()["gate"]["categories"][0]
    assert (new_gate["status"], new_gate["verified"]) == ("CLOSED", 1)
    assert route(api, OLD).json()["gate"] == old_gate

def test_combined_mount_and_explicit_replay(client, headers, monkeypatch, paid_memory_tenants):
    import combined_app
    from fastapi.testclient import TestClient
    monkeypatch.setattr(combined_app.app, "state", client.app.state)
    combined = TestClient(combined_app.app, headers=headers)
    try:
        base = "/jm/v1"
        created = combined.post(base + "/spaces", json=config("dated", CUT))
        assert created.status_code == 201, created.text
        sid = created.json()["id"]
        assert combined.get(base + "/spaces/route", params={"as_of": CUT}).json()["id"] == sid
        body = {"category": "routine", "reference": {"reference_id": "case-policy"}, "factors": {"age": 0.7}}
        issued = combined.post(base + "/score", json={**body, "as_of": CUT})
        assert issued.status_code == 201, issued.text
        replay = combined.post(base + "/spaces/" + sid + "/score", json=body)
        assert replay.json()["receipt_id"] == issued.json()["receipt_id"]
    finally:
        combined.close()


@pytest.mark.asyncio
async def test_pg_concurrent_policy_writers(pg_schema, api_environment):
    import asyncio
    from fastapi import HTTPException
    from jm_hosted.models import SpaceCreate
    from jm_hosted.storage import flows
    from tests.test_concurrency import _request, _setup

    store = pg_schema.store()
    try:
        owner, _ = await _setup(store, paid=True, spaces_count=0)
        async def attempt(name):
            try:
                return await flows.create_space(store, owner, SpaceCreate.model_validate(config(name, OLD, CUT)), _request())
            except HTTPException as error:
                return error
        outcomes = await asyncio.gather(attempt("east"), attempt("west"))
        failures = [r for r in outcomes if isinstance(r, HTTPException)]
        assert len(failures) == 1 and failures[0].status_code == 409
        winners = [str(r.id) for r in outcomes if not isinstance(r, HTTPException)]
        detail: object = failures[0].detail
        assert isinstance(detail, dict) and detail["space_ids"][1:] == winners
    finally:
        await store.engine.dispose()

def test_migration_preserves_live_policy_dates(api, migrated_url):
    from alembic import command
    from alembic.config import Config
    create(api, "policy", CUT)
    with pytest.raises(RuntimeError, match="policy dates"):
        command.downgrade(Config("alembic.ini"), "037_decision_chains")
    # SQLite commits earlier revisions before the guarded policy downgrade stops.
    command.upgrade(Config("alembic.ini"), "head")
    assert route(api, CUT).json()["config"]["effective_from"] == CUT

def test_multiple_dated_matches_are_ambiguous(api, migrated_url):
    from datetime import date
    first = create(api, "old", None, CUT)
    second = create(api, "new", CUT)
    engine = create_engine(migrated_url)
    with engine.begin() as conn:
        conn.execute(update(spaces).where(spaces.c.id == second["id"]).values(effective_from=date.fromisoformat(OLD)))
    engine.dispose()
    for response in (route(api, OLD), score(api, OLD)):
        assert response.status_code == 409
        assert set(response.json()["detail"]["space_ids"]) == {first["id"], second["id"]}


def test_routed_score_obeys_target_erasure_fence(api, migrated_url):
    from sqlalchemy import text
    target = create(api, "policy", CUT)
    engine = create_engine(migrated_url)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO entity_erasure_barriers (space_id) VALUES (:space)"), {"space": target["id"]})
    engine.dispose()
    assert score(api, CUT).status_code == 410
