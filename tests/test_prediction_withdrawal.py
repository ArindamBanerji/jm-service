"""Historical prediction snapshots at the disclosure and withdrawal boundaries."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from db.content_retention import prediction_snapshot_metadata
from db.models import LabelContent, Prediction
from db.withdrawal import initialize
from tests.harness.conftest import asyncpg_backend as anyio_backend, db_engine, factory, wire
from tests.harness.fixtures.factory import Factory, Wire
from tests.harness.fixtures.pg_schema import database
from tests.test_withdrawal_recovery import wire_context


MARKER = "historical-source-fragment"
SPAN = {"start": 1, "end": 5, "label": "A"}
METADATA = {"content_type": "text_ner", "spans": [SPAN], "tags": [], "image_url": None}


async def historical_prediction(w: Wire, name: str) -> tuple[str, UUID]:
    project = (await w.request("POST", "/v1/projects", status=201, json={
        "name": name, "public_domain_id": name, "categories": ["A", "B"],
        "actions": ["approve", "reject"], "factors": ["quality", "difficulty"],
    })).json()["id"]
    created = await w.request("POST", f"/v1/projects/{project}/predictions", status=201, json={
        "request_key": "import", "items": [{"label_id": "review", "source": "model",
        "model_version": "v1", "model_confidence": .9, "annotator_id": "reviewer", "category": "A",
        "factors": {"quality": .8, "difficulty": .2}, "text": MARKER}]})
    identity = UUID(created.json()["results"][0]["id"])
    async with w.factory.sessions.begin() as session:
        row = await session.get(Prediction, identity)
        assert row is not None and row.original_content == {"text": None, "content": None}
        spans = [{**SPAN, "text": MARKER}, MARKER]
        row.original_content = {"text": MARKER, "unknown": MARKER, "content": {
            **METADATA, "spans": spans, "source_text": MARKER}}
        session.add(LabelContent(label_log_id=row.original_label_log_id, content_type="text_ner",
                                 spans_json=spans, tags_json=[]))
    return project, identity


async def assert_reads_are_clean(w: Wire, project: str) -> None:
    path = f"/v1/projects/{project}"
    for detail_path in (path + "/labels/review", path + "/labels/items/review",
                        f"/v1/labels/{project}/items/review"):
        detail = await w.request("GET", detail_path)
        assert MARKER not in detail.text
        assert detail.json()["prediction"]["original_content"] == {"text": None, "content": METADATA}
        assert detail.json()["content"]["spans"] == [SPAN]
    summary = await w.request("GET", path + "/predictions")
    assert MARKER not in summary.text and summary.json()["items"][0]["spans"] == []
    queue = await w.request("GET", path + "/predictions?projection=full")
    assert MARKER not in queue.text and queue.json()["items"][0]["spans"] == [SPAN]
    for fmt in ("jsonl", "csv"):
        export = await w.request("GET", path + "/export?format=" + fmt)
        assert "review" in export.text and MARKER not in export.text


@pytest.mark.anyio
async def test_historical_prediction_reads_and_project_scoped_withdrawal(wire: Wire) -> None:
    project, identity = await historical_prediction(wire, "first")
    _, neighbor = await historical_prediction(wire, "neighbor")
    await assert_reads_are_clean(wire, project)
    await wire.request("PATCH", f"/v1/projects/{project}/consent", json={"content_consent": True})
    await assert_reads_are_clean(wire, project)
    await wire.request("DELETE", f"/v1/projects/{project}/consent")
    async with wire.factory.sessions() as session:
        row = await session.get(Prediction, identity)
        other = await session.get(Prediction, neighbor)
        assert row is not None and row.original_content == {"text": None, "content": METADATA}
        assert other is not None and MARKER in json.dumps(other.original_content)
    await assert_reads_are_clean(wire, project)


@pytest.mark.anyio
async def test_prewithdrawal_prediction_backup_scrubbed_on_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    journal = tmp_path / "independent.sqlite"
    initialize(journal)
    monkeypatch.setenv("DLJ_WITHDRAWAL_JOURNAL", str(journal))
    restored = tmp_path / "restore"
    restored.mkdir()
    async with database(tmp_path, True) as engine:
        live = Factory(async_sessionmaker(engine, expire_on_commit=False))
        async with wire_context(live, engine, tmp_path, monkeypatch) as w:
            project, identity = await historical_prediction(w, "recover")
            key = w.client.headers["X-Api-Key"]
            await w.request("PATCH", f"/v1/projects/{project}/consent", json={"content_consent": True})
            with closing(sqlite3.connect(tmp_path / "modern.db")) as source:
                with closing(sqlite3.connect(restored / "modern.db")) as backup:
                    source.backup(backup)
            await w.request("DELETE", f"/v1/projects/{project}/consent")
    async with database(restored, True, initialize=False) as engine:
        backup_factory = Factory(async_sessionmaker(engine, expire_on_commit=False))
        async with backup_factory.sessions() as session:
            assert MARKER in json.dumps(await session.scalar(select(Prediction.original_content)))
        monkeypatch.setattr(backup_factory, "user", AsyncMock(return_value=key))
        async with wire_context(backup_factory, engine, restored, monkeypatch) as w:
            async with backup_factory.sessions() as session:
                row = await session.get(Prediction, identity)
                assert row is not None and row.original_content == {"text": None, "content": METADATA}
            await assert_reads_are_clean(w, project)


def test_historical_media_keeps_only_typed_references() -> None:
    revision = uuid4()
    reference = {"content_ref": str(revision), "sha256": "a" * 64}
    row = Prediction(original_label_log_id=revision)
    for media, stored, visible in [
        ("https://cdn.example/frame.png", "https://cdn.example/frame.png", "https://cdn.example/frame.png"),
        ({**reference, "text": MARKER}, reference, None), ("data:image/png;base64," + MARKER, None, None),
    ]:
        row.original_content = {"text": MARKER, "content": {
            "content_type": "image_classification", "image_url": media}}
        clean = prediction_snapshot_metadata(row, keep_media_ref=True)
        assert MARKER not in json.dumps(clean) and clean["content"]["image_url"] == stored
        assert prediction_snapshot_metadata(row)["content"]["image_url"] == visible
