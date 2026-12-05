from pathlib import Path
from unittest.mock import create_autospec
from uuid import uuid4

import jm_service
import pytest
from fastapi import HTTPException
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from starlette.requests import Request

from db.connection import commit_write
from db.models import ApiKey
from e2e.dlj_db_fix import set_starter
from jm_service import app
from label_health.api import _analyze_request


@pytest.mark.asyncio
async def test_demo_key_update_only_changes_selected_eligible_key(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{(tmp_path / 'keys.db').as_posix()}"
    engine = create_async_engine(url)
    keys = [uuid4() for _ in range(3)]
    try:
        async with engine.begin() as conn:
            table = ApiKey.metadata.tables[ApiKey.__tablename__]
            await conn.run_sync(table.create)
            await conn.execute(insert(ApiKey), [
                {"id": key, "key_hash": key.hex, "tenant_id": key.hex, "tenant_name": name}
                for key, name in zip(keys, ["demo", "other", "ops-test"])
            ])
        assert await set_starter(url, keys[0])
        assert not await set_starter(url, keys[2])
        async with engine.connect() as conn:
            rows = await conn.execute(select(ApiKey.id, ApiKey.tier))
            assert dict(rows.tuples().all()) == dict(zip(keys, ["starter", "trial", "trial"]))
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_commit_failure_survives_rollback_failure(caplog: pytest.LogCaptureFixture) -> None:
    session = create_autospec(AsyncSession, instance=True)
    session.commit.side_effect = RuntimeError("sensitive commit payload")
    session.rollback.side_effect = ValueError("sensitive rollback payload")
    with pytest.raises(HTTPException) as failure:
        await commit_write(session)
    session.rollback.assert_awaited_once()
    assert failure.value.status_code == 500
    assert "RuntimeError" in failure.value.detail
    assert "rollback failed: ValueError" in caplog.text
    assert "sensitive" not in caplog.text + failure.value.detail


@pytest.mark.parametrize("length", [b"-1", b"+10", b"1.5"])
@pytest.mark.asyncio
async def test_report_rejects_malformed_length_before_reading(length: bytes) -> None:
    request: Request = Request({"type": "http", "headers": [(b"content-length", length)]})
    with pytest.raises(HTTPException) as failure:
        await _analyze_request(request, "json")
    assert failure.value.status_code == 400


def test_openapi_matches_download_media_types() -> None:
    paths = app.openapi()["paths"]
    assert set(paths["/dlj_client.py"]["get"]["responses"]["200"]["content"]) == {"text/x-python"}
    export = paths["/v1/projects/{domain_id}/export"]["get"]["responses"]["200"]
    assert set(export["content"]) == {"application/x-ndjson", "text/csv", "application/octet-stream"}
    for suffix, media in [("/report", "text/html"), ("/report/pdf", "application/pdf")]:
        ok = paths["/v1/label-health" + suffix]["post"]["responses"]["200"]
        assert set(ok["content"]) == {media}


def test_legacy_credentials_migrate_with_ownership(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jm_service, "DB_PATH", str(tmp_path / "legacy.db"))
    jm_service.init_db()
    legacy = "jm_" + uuid4().hex[:24]
    with jm_service.get_db() as db:
        db.execute("INSERT INTO tenants VALUES (?, 'Existing', 0)", (legacy,))
        db.execute("INSERT INTO domains VALUES ('domain', ?, '{}', '{}', 0, 0)", (legacy,))
        db.execute("INSERT INTO decision_log (decision_id, domain_id, tenant_key, factors_json, category, "
                   "recommended_action, confidence, scored_at) VALUES ('decision', 'domain', ?, '[]', 'A', 'yes', 1, 0)",
                   (legacy,))
    jm_service.init_db()
    jm_service.init_db()
    digest = jm_service.get_tenant(legacy)
    assert digest != legacy
    with jm_service.get_db() as db:
        assert db.execute("SELECT api_key FROM tenants").fetchone()[0] == digest
        assert db.execute("SELECT tenant_key FROM domains").fetchone()[0] == digest
        assert db.execute("SELECT tenant_key FROM decision_log").fetchone()[0] == digest
    with pytest.raises(HTTPException) as failure:
        jm_service.get_tenant(digest)
    assert failure.value.status_code == 401
