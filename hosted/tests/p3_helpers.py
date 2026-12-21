from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4
import secrets
from shutil import copyfile
import string

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from jm_hosted.config import Settings
from jm_hosted.storage.erasure import schema as journal_schema
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.main import create_app
from fastapi import FastAPI


@pytest.fixture
def api_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    journal = "sqlite:///" + (tmp_path / "api-journal.db").as_posix()
    engine = create_engine(journal)
    journal_schema.create_all(engine)
    engine.dispose()
    monkeypatch.setenv("JM_PURGE_JOURNAL_URL", journal)
    monkeypatch.setenv("KEY_PEPPER", "test-pepper-12345")
    monkeypatch.setenv("OPERATOR_TOKEN", "test-operator")
    monkeypatch.setenv("ZDR_MASTER_KEY", "x" * 32)
    monkeypatch.setenv("CURSOR_SIGNING_KEY", "k" * 32)
    monkeypatch.setenv("HOOK_ENCRYPTION_KEY", Fernet.generate_key().decode())


def isolated_app(url: str, store: PostgresStore) -> FastAPI:
    """Use the private schema already selected by the PostgreSQL test engine."""
    return create_app(settings=Settings(database_url=url, jm_db_schema="jm"), store=store)



@pytest.fixture(scope="session")
def migrated_sqlite_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build an empty, closed database once per pytest worker."""
    path = tmp_path_factory.mktemp("sqlite-template") / "head.db"
    hosted_root = Path(__file__).resolve().parents[1]
    config = Config(str(hosted_root / "alembic.ini"))
    config.set_main_option("script_location", str(hosted_root / "migrations"))
    with pytest.MonkeyPatch.context() as env:
        env.setenv("DATABASE_URL", "sqlite:///" + path.as_posix())
        command.upgrade(config, "head")
    return path


@pytest.fixture
def migrated_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, migrated_sqlite_template: Path) -> str:
    path = tmp_path / "jm.db"
    copyfile(migrated_sqlite_template, path)
    url = "sqlite:///" + path.as_posix()
    monkeypatch.setenv("DATABASE_URL", url)
    return url


@pytest.fixture
def db_client(migrated_url: str, api_environment: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("JM_DB_SCHEMA", "jm")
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
