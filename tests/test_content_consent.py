"""Owner consent and bounded text retention; metadata stays available."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from db.content_retention import purge_expired_content
from db.models import Domain, LabelContent, LabelLog, RetainedText
from safety.preprocessor import AnnotatorAliases, preprocess
from tests.harness.conftest import anyio_backend, db_engine, factory, wire
from tests.harness.fixtures.factory import Wire


async def project_id(wire: Wire) -> str:
    async with wire.factory.sessions() as session:
        row = await session.scalar(select(Domain).where(Domain.public_domain_id == "demo"))
        assert row is not None
        return str(row.id)


def batch(label_id: str, text: str = "Clinical note without identifiers") -> dict:
    return {"request_key": f"key-{label_id}", "items": [{
        "label_id": label_id, "category": "A", "annotator_id": "researcher",
        "factors": {"quality": .8, "difficulty": .2}, "text": text}]}


@pytest.mark.anyio
async def test_owner_can_set_and_read_consent(wire: Wire) -> None:
    await wire.factory.domain()
    identity = await project_id(wire)
    response = await wire.request("PATCH", f"/v1/projects/{identity}/consent",
                                  json={"content_consent": True, "content_ttl_days": 90})
    assert response.json()["content_consent"] is True
    assert response.json()["content_consent_at"] is not None
    assert response.json()["content_ttl_days"] == 90
    checked = await wire.request("GET", f"/v1/projects/{identity}/consent")
    assert checked.json() == response.json()


@pytest.mark.anyio
async def test_only_owner_can_set_consent(wire: Wire) -> None:
    await wire.factory.domain()
    identity = await project_id(wire)
    outsider = await wire.factory.user("other-tenant")
    await wire.request("PATCH", f"/v1/projects/{identity}/consent", status=404,
                       headers={"X-Api-Key": outsider},
                       json={"content_consent": True, "content_ttl_days": 90})


@pytest.mark.anyio
async def test_withdrawal_blocks_reconsent(wire: Wire) -> None:
    await wire.factory.domain()
    identity = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{identity}/consent",
                       json={"content_consent": True})
    withdrawn = await wire.request("DELETE", f"/v1/projects/{identity}/consent")
    assert withdrawn.json()["content_consent"] is False
    assert withdrawn.json()["content_consent_at"] is None
    assert withdrawn.json()["content_withdrawn_at"] is not None
    await wire.request("PATCH", f"/v1/projects/{identity}/consent", status=409,
                       json={"content_consent": True})


@pytest.mark.anyio
async def test_upload_with_both_gates_retains_and_reads_text(wire: Wire) -> None:
    await wire.factory.domain()
    identity = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{identity}/consent",
                       json={"content_consent": True})
    await wire.request("POST", "/v1/projects/demo/upload?include_text=true",
                       json=batch("opted"))
    detail = await wire.request("GET", "/v1/projects/demo/labels/opted")
    assert detail.json()["text"] == "Clinical note without identifiers"
    assert detail.json()["content_stripped"] is False
    async with wire.factory.sessions() as session:
        row = await session.scalar(select(LabelLog).where(LabelLog.label_id == "opted"))
        assert row is not None and row.text is None
        retained = await session.get(RetainedText, row.id)
        assert retained is not None and retained.text == detail.json()["text"]
        assert retained.expires_at > retained.created_at


@pytest.mark.anyio
async def test_consent_without_request_flag_stays_stripped(wire: Wire) -> None:
    await wire.factory.domain()
    identity = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{identity}/consent",
                       json={"content_consent": True})
    await wire.request("POST", "/v1/projects/demo/upload", json=batch("no-flag"))
    detail = await wire.request("GET", "/v1/projects/demo/labels/no-flag")
    assert detail.json()["text"] is None and detail.json()["content_stripped"] is True


@pytest.mark.anyio
async def test_request_flag_without_consent_stays_stripped(wire: Wire) -> None:
    await wire.factory.domain()
    await wire.request("POST", "/v1/projects/demo/upload?include_text=true",
                       json=batch("no-consent"))
    async with wire.factory.sessions() as session:
        assert (await session.scalars(select(RetainedText))).all() == []
    detail = await wire.request("GET", "/v1/projects/demo/labels/no-consent")
    assert detail.json()["text"] is None


@pytest.mark.anyio
async def test_consented_text_still_rejects_pii_atomically(wire: Wire) -> None:
    await wire.factory.domain()
    identity = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{identity}/consent",
                       json={"content_consent": True})
    payload = {"request_key": "pii-batch", "items": [
        batch("safe")["items"][0], batch("private", "person@example.com")["items"][0]]}
    response = await wire.request("POST", "/v1/projects/demo/upload?include_text=true",
                                  status=422, json=payload)
    assert "person@example.com" not in response.text
    async with wire.factory.sessions() as session:
        assert (await session.scalars(select(LabelLog))).all() == []


@pytest.mark.anyio
async def test_ttl_purge_is_idempotent_and_keeps_metadata(wire: Wire) -> None:
    await wire.factory.domain()
    identity = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{identity}/consent",
                       json={"content_consent": True, "content_ttl_days": 1})
    await wire.request("POST", "/v1/projects/demo/upload?include_text=true",
                       json=batch("expired"))
    async with wire.factory.sessions.begin() as session:
        row = await session.scalar(select(LabelLog).where(LabelLog.label_id == "expired"))
        assert row is not None
        retained = await session.get(RetainedText, row.id)
        assert retained is not None
        retained.created_at = datetime.now(timezone.utc) - timedelta(days=2)
    async with wire.factory.sessions.begin() as session:
        assert await purge_expired_content(session) == {identity: 1}
    async with wire.factory.sessions.begin() as session:
        assert await purge_expired_content(session) == {}
        assert await session.scalar(select(LabelLog).where(LabelLog.label_id == "expired")) is not None
    detail = await wire.request("GET", "/v1/projects/demo/labels/expired")
    assert detail.json()["text"] is None


@pytest.mark.anyio
async def test_expired_text_is_hidden_before_worker_purges(wire: Wire) -> None:
    await wire.factory.domain()
    identity = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{identity}/consent",
                       json={"content_consent": True})
    await wire.request("POST", "/v1/projects/demo/upload?include_text=true",
                       json=batch("hidden-expired"))
    async with wire.factory.sessions.begin() as session:
        row = await session.scalar(select(LabelLog).where(LabelLog.label_id == "hidden-expired"))
        assert row is not None
        retained = await session.get(RetainedText, row.id)
        assert retained is not None
        retained.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    detail = await wire.request("GET", "/v1/projects/demo/labels/hidden-expired")
    assert detail.json()["text"] is None and detail.json()["content_stripped"] is True
    queue = await wire.request("GET", "/v1/projects/demo/labels/pending")
    assert queue.json()[0]["text_preview"] is None


@pytest.mark.anyio
async def test_text_search_stops_at_withdrawal(wire: Wire) -> None:
    await wire.factory.domain()
    identity = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{identity}/consent",
                       json={"content_consent": True})
    await wire.request("POST", "/v1/projects/demo/upload?include_text=true",
                       json=batch("searchable", "Unique clinical phrase"))
    before = await wire.request("GET", f"/v1/projects/{identity}/next-batch?search=unique")
    assert before.json()["total_pending"] == 1
    await wire.request("DELETE", f"/v1/projects/{identity}/consent")
    after = await wire.request("GET", f"/v1/projects/{identity}/next-batch?search=unique")
    assert after.json()["total_pending"] == 0
    metadata = await wire.request("GET", f"/v1/projects/{identity}/next-batch")
    assert metadata.json()["total_pending"] == 1


@pytest.mark.anyio
async def test_withdrawal_purges_all_retained_text_not_metadata(wire: Wire) -> None:
    await wire.factory.domain()
    identity = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{identity}/consent",
                       json={"content_consent": True})
    await wire.request("POST", "/v1/projects/demo/upload?include_text=true",
                       json=batch("withdrawn"))
    await wire.request("DELETE", f"/v1/projects/{identity}/consent")
    async with wire.factory.sessions() as session:
        assert (await session.scalars(select(RetainedText))).all() == []
        assert await session.scalar(select(LabelLog).where(LabelLog.label_id == "withdrawn")) is not None
    detail = await wire.request("GET", "/v1/projects/demo/labels/withdrawn")
    assert detail.json()["text"] is None


@pytest.mark.anyio
async def test_withdrawal_scrubs_legacy_inline_text_and_spans(wire: Wire) -> None:
    await wire.factory.domain()
    identity = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{identity}/consent",
                       json={"content_consent": True})
    await wire.factory.label("legacy")
    async with wire.factory.sessions.begin() as session:
        row = await session.scalar(select(LabelLog).where(LabelLog.label_id == "legacy"))
        assert row is not None
        row.notes = "Raw note"
        session.add(LabelContent(label_log_id=row.id, content_type="text_ner",
                                 spans_json=[{"start": 0, "end": 6, "label": "A",
                                              "text": "Sample"}, "raw source"], tags_json=[]))
    await wire.request("DELETE", f"/v1/projects/{identity}/consent")
    async with wire.factory.sessions() as session:
        row = await session.scalar(select(LabelLog).where(LabelLog.label_id == "legacy"))
        assert row is not None and row.text is None and row.notes is None
        content = await session.scalar(select(LabelContent).where(LabelContent.label_log_id == row.id))
        assert content is not None and content.spans_json == [{"start": 0, "end": 6, "label": "A"}]


def test_preprocessor_requires_both_flags_and_validates_retained_text() -> None:
    aliases = AnnotatorAliases("tenant")
    row = {"category": "A", "annotator_id": "researcher", "text": "Safe source"}
    assert "text" not in preprocess(row, aliases, include_text=True)
    assert "text" not in preprocess(row, aliases, content_consent=True)
    assert preprocess(row, aliases, include_text=True, content_consent=True)["text"] == "Safe source"
