from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update

from jm_hosted.db.models import api_keys
from tests.p3_helpers import tenant

ROTATE = "/v1/account/rotate-key"
STATUS = "/v1/account/retention"


def test_rotation_chain(db_client: TestClient) -> None:
    _, headers = tenant(db_client)
    response = db_client.post(ROTATE, headers=headers)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    data = response.json()
    first = {"X-API-Key":data["api_key"]}
    assert 86390 < (datetime.fromisoformat(data["old_key_expires_at"]) - datetime.now(timezone.utc)).total_seconds() <= 86400
    second = db_client.post(ROTATE, headers=first)
    assert second.status_code == 200 and second.json()["api_key"] != data["api_key"]
    for active in (headers, first, {"X-API-Key":second.json()["api_key"]}):
        assert db_client.get(STATUS, headers=active).status_code == 200
    assert db_client.post(ROTATE, headers=headers).status_code == 409


def test_expired_key(db_client: TestClient, migrated_url: str) -> None:
    tid, headers = tenant(db_client)
    data = db_client.post(ROTATE, headers=headers).json()
    engine = create_engine(migrated_url)
    with engine.begin() as conn:
        conn.execute(update(api_keys).where(api_keys.c.tenant_id == tid, api_keys.c.rotation_expires_at.is_not(None))
                     .values(rotation_expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))
    engine.dispose()
    response = db_client.get(STATUS, headers=headers)
    assert response.status_code == 401 and response.json()["detail"] == "Key rotated. Use your new key."
    assert db_client.get(STATUS, headers={"X-API-Key":data["api_key"]}).status_code == 200


def test_concurrent_rotation(db_client: TestClient) -> None:
    _, headers = tenant(db_client)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: db_client.post(ROTATE, headers=headers).status_code, range(2)))
    assert sorted(results) == [200, 409]


@pytest.mark.parametrize(("path","method"), [(ROTATE,"POST"),(STATUS,"GET")])
def test_anonymous_denied(db_client: TestClient, path: str, method: str) -> None:
    assert db_client.request(method,path).status_code == 401


@pytest.mark.parametrize("role", ["scorer","verifier"])
def test_account_requires_owner(db_client: TestClient, role: str) -> None:
    tid, owner = tenant(db_client)
    issued = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role":role})
    headers = {"X-API-Key":issued.json()["api_key"]}
    assert db_client.post(ROTATE, headers=headers).status_code == 403
    assert db_client.get(STATUS, headers=headers).status_code == 403


def test_revocation_invalidates_grace_alias(db_client: TestClient, migrated_url: str) -> None:
    tid, headers = tenant(db_client)
    engine = create_engine(migrated_url)
    with engine.connect() as conn:
        original_id = conn.scalar(select(api_keys.c.id).filter_by(tenant_id=tid))
    new = db_client.post(ROTATE, headers=headers).json()["api_key"]
    with engine.begin() as conn:
        alias = conn.scalar(select(api_keys.c.rotation_parent_id).where(api_keys.c.rotation_expires_at.is_not(None)))
        assert alias == original_id
        conn.execute(update(api_keys).where(api_keys.c.id == original_id).values(revoked_at=datetime.now(timezone.utc)))
    engine.dispose()
    for credential in (headers, {"X-API-Key":new}):
        assert db_client.get(STATUS, headers=credential).status_code == 401
