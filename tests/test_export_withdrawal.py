from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx
import pytest
import starlette.responses
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from starlette.types import Message, Receive, Scope, Send

import jm_service
import labeling_router
from db.models import Domain, LabelLog, ProjectExportSlot, RetainedText
from tests.harness.conftest import anyio_backend, db_engine, factory, wire
from tests.harness.fixtures.factory import Wire
from tests.test_content_consent import project_id

pytestmark = pytest.mark.anyio


async def _seed(wire: Wire) -> str:
    await wire.factory.domain()
    project = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{project}/consent", json={"content_consent": True})
    now = datetime.now(timezone.utc)
    for index in range(2):
        label_id = f"export-{index}"
        await wire.factory.label(label_id)
        async with wire.factory.sessions.begin() as session:
            row_id = (await session.scalars(select(LabelLog.id).where(LabelLog.label_id == label_id))).one()
            session.add(RetainedText(label_log_id=row_id, text="source" * 7000, created_at=now,
                                     expires_at=now + timedelta(days=1)))
    return project


async def _assert_lease_released(wire: Wire, project: str) -> None:
    async with wire.factory.sessions() as session:
        assert await session.scalar(select(ProjectExportSlot.lease_token).where(
            ProjectExportSlot.project_id == UUID(project), ProjectExportSlot.lease_token.is_not(None))) is None


@pytest.mark.parametrize("fmt", ["jsonl", "csv"])
async def test_withdrawal_before_first_export_byte(wire: Wire, monkeypatch, fmt: str) -> None:
    project = await _seed(wire)
    path = f"/v1/projects/{project}"
    rows = labeling_router._export_rows

    async def withdraw_after_snapshot(*args, **kwargs):
        async for row in rows(*args, **kwargs):
            yield row
        await wire.request("DELETE", path + "/consent")

    monkeypatch.setattr(labeling_router, "_export_rows", withdraw_after_snapshot)
    denied = await wire.request("GET", path + "/export?format=" + fmt, status=409)
    assert denied.headers["cache-control"] == "no-store"
    assert "sourcesource" not in denied.text
    await _assert_lease_released(wire, project)
    monkeypatch.setattr(labeling_router, "_export_rows", rows)
    fresh = await wire.request("GET", path + "/export?format=" + fmt)
    assert "export-0" in fresh.text and "sourcesource" not in fresh.text


async def test_withdrawal_between_chunks_aborts_sensitive_stream(wire: Wire, monkeypatch) -> None:
    project = await _seed(wire)
    path = f"/v1/projects/{project}"
    iterate = starlette.responses.iterate_in_threadpool
    chunks: list[bytes] = []
    finished = False

    async def withdraw_between_chunks(iterator):
        async for chunk in iterate(iterator):
            yield chunk
            if len(chunks) == 1:
                await wire.request("DELETE", path + "/consent")

    async def observe(scope: Scope, receive: Receive, send: Send) -> None:
        async def record(message: Message) -> None:
            nonlocal finished
            if message["type"] == "http.response.body":
                if message.get("body"):
                    # The withdrawal writer must be fenced until the actual ASGI send returns.
                    async with wire.factory.sessions() as other:
                        if other.get_bind().dialect.name == "sqlite":
                            await other.execute(text("PRAGMA busy_timeout=0"))
                            with pytest.raises(DBAPIError, match="locked"):
                                await other.execute(text("BEGIN IMMEDIATE"))
                        else:
                            with pytest.raises(DBAPIError, match="lock"):
                                await other.execute(select(Domain.id).where(
                                    Domain.id == UUID(project)).with_for_update(nowait=True))
                    chunks.append(message["body"])
                finished = not message.get("more_body", False)
            await send(message)
        await jm_service.app(scope, receive, record)

    monkeypatch.setattr(starlette.responses, "iterate_in_threadpool", withdraw_between_chunks)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=observe), base_url="http://harness.test",
                                 headers=wire.client.headers) as client:
        with pytest.raises(RuntimeError, match="consent or retention changed"):
            await client.get(path + "/export")
    assert len(chunks) == 1 and len(chunks[0]) == 65536 and b"sourcesource" in chunks[0]
    assert not finished
    await _assert_lease_released(wire, project)
