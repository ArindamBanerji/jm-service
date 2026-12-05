from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4
import secrets
import string

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from jm_hosted.main import create_app


@pytest.fixture
def migrated_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    url = "sqlite:///" + (tmp_path / "jm.db").as_posix()
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    return url


@pytest.fixture
def db_client(migrated_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("KEY_PEPPER", "test-pepper")
    monkeypatch.setenv("OPERATOR_TOKEN", "test-operator")
    monkeypatch.setenv("ZDR_MASTER_KEY", "x" * 32)
    with TestClient(create_app()) as client:
        yield client


def tenant(client: TestClient, zdr: bool = False) -> tuple[str, dict[str, str]]:
    response = client.post("/v1/tenants", headers={"Authorization": "Bearer test-operator"},
                           json={"email": f"{uuid4()}@example.test", "zdr": zdr})
    assert response.status_code == 201, response.text
    return response.json()["tenant_id"], {"Authorization": "Bearer " + response.json()["owner_key"]}


def space(client: TestClient, headers: dict[str, str]) -> str:
    response = client.post("/v1/spaces", headers=headers,
        json={"name": "schedule", "categories": ["routine"], "actions": ["do", "wait"],
              "factors": ["age"], "oracle_policy": "fixture"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def score(client: TestClient, headers: dict[str, str], space_id: str, value: float = 0.5) -> dict:
    request_headers = {**headers, "Idempotency-Key": str(uuid4())}
    response = client.post(f"/v1/spaces/{space_id}/score", headers=request_headers,
                           json={"reference": {"reference_id": "case_" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(16))}, "category": "routine",
                                 "factors": {"age": value}})
    assert response.status_code == 201, response.text
    return response.json()
