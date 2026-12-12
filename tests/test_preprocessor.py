"""Metadata projection and PII safety at the annotation boundary."""
import re
import logging
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import pandas as pd
from fastapi import HTTPException

from safety.preprocessor import (AnnotatorAliases, parse_annotation_json, preprocess,
                                 strip_content, validate_fields)
from tests.harness.conftest import asyncpg_backend as anyio_backend, db_engine, factory, wire
from tests.harness.fixtures.factory import Wire
from sqlalchemy import select
from db.models import AnnotatorAlias, LabelContent, LabelLog
from label_health.api import _run_sync
from test_label_health import client, sample, upload


@pytest.mark.parametrize("field", ["text", "image_data", "raw_content", "base64",
                                     "content", "body", "full_text", "source_text"])
def test_content_fields_are_removed(field: str) -> None:
    assert strip_content({field: "raw source", "category": "A"}) == {"category": "A"}


def test_allowlisted_metadata_survives() -> None:
    result = strip_content({"label_class": "A", "bbox": {"x": 2, "y": 3, "width": 4, "height": 5},
                            "spans": [{"start": 4, "end": 9, "label": "ORG"}]})
    assert result["bbox"] == {"x": 2, "y": 3, "width": 4, "height": 5}
    assert result["spans"] == [{"start": 4, "end": 9, "label": "ORG"}]


def test_nested_and_unknown_fields_are_removed() -> None:
    result = strip_content({"annotation": {"text": "private", "label": "A",
                                                   "unknown": "private"}, "unknown": "private"})
    assert result == {"annotation": {"label": "A"}}


def test_normalized_content_field_is_removed() -> None:
    assert strip_content({"ｔｅｘｔ": "private", "category": "A"}) == {"category": "A"}


def test_alias_is_stable_and_tenant_scoped() -> None:
    first = AnnotatorAliases("tenant-one")
    second = AnnotatorAliases("tenant-two")
    assert first.alias("alice") == first.alias("alice") == "Annotator A1"
    assert first.alias("bob") == "Annotator A2"
    assert second.alias("alice") == "Annotator A1"
    assert re.fullmatch(r"Annotator A[1-9]\d*", first.alias("alice"))


def test_alias_prefix_collision_extends_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    class Digest:
        def __init__(self, value: str) -> None:
            self.value = value

        def hexdigest(self) -> str:
            return self.value

    def fake_hash(data: bytes) -> Digest:
        return Digest("12345678aa" if data.startswith(b"alice") else "12345678bb")

    monkeypatch.setattr("safety.preprocessor.hashlib.sha256", fake_hash)
    aliases = AnnotatorAliases("tenant")
    assert aliases.alias("alice") == "Annotator A1"
    assert aliases.alias("bob") == "Annotator A2"
    assert {len(key) for key in aliases._prefixes} == {8, 10}


@pytest.mark.parametrize("field,value", [
    ("category", "somebody@example.com"),
    ("label_id", "415-555-2671"),
    ("file_reference", "123-45-6789"),
    ("tag", "ａｌｉｃｅ＠example.com"),
])
def test_retained_pii_reports_only_field_path(field: str, value: str) -> None:
    assert validate_fields({field: value}) == [field]
    with pytest.raises(HTTPException) as failure:
        preprocess({field: value}, AnnotatorAliases("tenant"))
    assert failure.value.status_code == 422
    assert value not in str(failure.value.detail)


def test_nested_pii_path_is_reported() -> None:
    assert validate_fields({"annotation": {"tags": ["safe", "alice@example.com"]}}) == [
        "annotation.tags[1]"]


def test_opaque_receipt_id_does_not_trigger_card_false_positive() -> None:
    opaque = "a1234567890123456789012345678901"
    assert validate_fields({"request_key": opaque, "label_id": opaque}) == []
    assert validate_fields({"request_key": "batch-50ed7d79-0196-4768-a863-c631103981c6-2"}) == []
    assert validate_fields({"label_id": "alice@example.com"}) == ["label_id"]


def test_invalid_factor_and_scalar_types_are_rejected() -> None:
    with pytest.raises(HTTPException) as factor:
        strip_content({"factors": {"quality": float("nan")}})
    with pytest.raises(HTTPException) as scalar:
        strip_content({"category": {"text": "hidden"}})
    with pytest.raises(HTTPException) as bbox:
        strip_content({"bbox": [1, 2, "bad", 4]})
    assert factor.value.status_code == scalar.value.status_code == bbox.value.status_code == 422


def test_pipeline_pseudonymizes_before_validation() -> None:
    clean = preprocess({"annotation": {"annotator_id": "alice@example.com", "label": "A",
                                       "text": "raw"}}, AnnotatorAliases("tenant"))
    assert clean == {"annotation": {"annotator_id": "Annotator A1", "label": "A"}}


@pytest.mark.anyio
async def test_project_batch_persists_metadata_only(wire: Wire) -> None:
    await wire.factory.domain()
    response = await wire.request("POST", "/v1/projects/demo/labels/batch", json={
        "request_key": "safe-1", "items": [{"label_id": "case-1", "category": "A",
        "annotator_id": "original reviewer", "text": "Private source text",
        "factors": {"quality": 0.8, "difficulty": 0.2},
        "content": {"content_type": "text_ner", "spans": [
            {"start": 0, "end": 7, "label": "A", "text": "Private"}]}}]})
    assert response.json()["batch_size"] == 1
    async with wire.factory.sessions() as session:
        row = await session.scalar(select(LabelLog).where(LabelLog.label_id == "case-1"))
        assert row is not None and row.text is None and row.notes is None
        assert row.annotator_id is not None and re.fullmatch(r"Annotator A[1-9]\d*", row.annotator_id)
        content = await session.scalar(select(LabelContent).where(LabelContent.label_log_id == row.id))
        assert content is not None and content.spans_json == [{"start": 0, "end": 7, "label": "A"}]


@pytest.mark.anyio
async def test_batch_pii_rejection_is_atomic(wire: Wire) -> None:
    await wire.factory.domain()
    items = [{"label_id": label, "category": category, "annotator_id": "reviewer",
              "factors": {"quality": 0.8, "difficulty": 0.2}}
             for label, category in [("safe", "A"), ("bad", "alice@example.com")]]
    await wire.request("POST", "/v1/projects/demo/labels/batch", status=422,
                       json={"request_key": "unsafe-1", "items": items})
    async with wire.factory.sessions() as session:
        assert (await session.scalars(select(LabelLog))).all() == []
        assert (await session.scalars(select(AnnotatorAlias))).all() == []


@pytest.mark.anyio
async def test_legacy_batch_rejects_pii_before_first_score(wire: Wire) -> None:
    await wire.factory.domain()
    rejected = await wire.request("POST", "/v1/labels/ingest/batch", status=422,
                                  json={"domain_id": "demo", "items": [
                                      {"label_id": "safe", "category": "A",
                                       "factors": {"quality": .8, "difficulty": .2}},
                                      {"label_id": "bad", "category": "alice@example.com",
                                       "factors": {"quality": .8, "difficulty": .2}}]})
    assert rejected.json()["detail"] == {"invalid_fields": ["category"]}
    async with wire.factory.sessions() as session:
        assert (await session.scalars(select(LabelLog))).all() == []


@pytest.mark.anyio
async def test_single_ingest_strips_source_and_aliases_reviewer(wire: Wire) -> None:
    await wire.factory.domain()
    await wire.request("POST", "/v1/labels/ingest", json={
        "domain_id": "demo", "label_id": "single", "category": "A",
        "annotator_id": "alice", "text": "Confidential source",
        "factors": {"quality": .8, "difficulty": .2}})
    async with wire.factory.sessions() as session:
        row = await session.scalar(select(LabelLog).where(LabelLog.label_id == "single"))
        assert row is not None and row.text is None
        assert row.annotator_id is not None and row.annotator_id.startswith("Annotator A")


@pytest.mark.anyio
async def test_content_edit_strips_span_text(wire: Wire) -> None:
    await wire.factory.domain()
    await wire.factory.label("editable")
    await wire.request("POST", "/v1/labels/demo/items/editable/content", status=201,
                       json={"content_type": "text_ner", "spans": [
                           {"start": 0, "end": 6, "label": "A", "text": "Sample"}]})
    async with wire.factory.sessions() as session:
        row = await session.scalar(select(LabelLog).where(LabelLog.label_id == "editable"))
        assert row is not None
        content = await session.scalar(select(LabelContent).where(LabelContent.label_log_id == row.id))
        assert content is not None and content.spans_json == [{"start": 0, "end": 6, "label": "A"}]


@pytest.mark.anyio
async def test_connector_strips_annotation_identity_and_source(wire: Wire) -> None:
    await wire.request("POST", "/v1/label-studio/configure", headers={"X-LS-Token": "harness-ls"},
                       json={"project_id": "safe-project", "domain_id": "demo",
                             "factor_map": {"quality": "data.quality", "difficulty": "data.difficulty"}})
    await wire.request("POST", "/v1/label-studio/webhook", headers={"X-LS-Token": "harness-ls"},
                       json={"project": "safe-project", "action": "ANNOTATION_CREATED",
                             "task": {"id": "source-task", "data": {"category": "A",
                                  "quality": .8, "difficulty": .2, "text": "Raw source"}},
                             "annotation": {"id": "source-id", "completed_by": "alice",
                                            "actual_action": "approve"}})
    async with wire.factory.sessions() as session:
        row = await session.scalar(select(LabelLog).where(LabelLog.source_task_id == "source-task"))
        assert row is not None and row.text is None
        assert row.annotator_id is not None and row.annotator_id.startswith("Annotator A")


@pytest.mark.anyio
async def test_connector_prediction_replay_matches_persisted_reviewer(wire: Wire) -> None:
    headers = {"X-LS-Token": "harness-ls"}
    task = {"id": "case-a", "annotator_id": "reviewer", "data": {
        "category": "A", "quality": .8, "difficulty": .2}}
    payload = {"project": "p", "tasks": [task]}
    first = await wire.request("POST", "/v1/label-studio/predict", headers=headers, json=payload)
    replay = await wire.request("POST", "/v1/label-studio/predict", headers=headers, json=payload)
    assert first.json() == replay.json()
    task["annotator_id"] = "other"
    await wire.request("POST", "/v1/label-studio/predict", headers=headers, json=payload, status=409)


@pytest.mark.anyio
async def test_prediction_source_metadata_rejects_pii_before_write(wire: Wire) -> None:
    await wire.factory.domain()
    rejected = await wire.request("POST", "/v1/projects/demo/predictions", status=422, json={
        "request_key": "predict-private", "items": [{
            "label_id": "pred-private", "category": "A", "source": "alice@example.com",
            "annotator_id": "model-a",
            "model_version": "v1", "model_confidence": .9,
            "factors": {"quality": .8, "difficulty": .2}}]})
    assert rejected.json()["detail"] == {"invalid_fields": ["source"]}
    async with wire.factory.sessions() as session:
        assert (await session.scalars(select(LabelLog))).all() == []


def test_report_upload_strips_content_and_pii_before_analysis(monkeypatch: pytest.MonkeyPatch,
                                                                tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    import label_health.api as api
    frame = sample().assign(text="private-source-marker", annotator_id="alice",
                            unknown_numeric=123)
    seen: list[pd.DataFrame] = []

    def capture(dataframe: pd.DataFrame, config: object) -> dict[str, object]:
        seen.append(dataframe)
        return {"warnings": []}

    monkeypatch.setattr(api, "run_analysis", capture)
    caplog.set_level(logging.INFO)
    assert _run_sync(frame.to_csv(index=False).encode(), "json") == {"warnings": []}
    assert len(seen) == 1
    clean = seen[0]
    assert "text" not in clean.columns
    assert "unknown_numeric" not in clean.columns
    assert clean["annotator_id"].str.startswith("Annotator A").all()
    assert "private-source-marker" not in caplog.text
    assert not list(tmp_path.iterdir())


def test_report_upload_rejects_normalized_pii() -> None:
    frame = sample().assign(category="ａｌｉｃｅ＠example.com")
    with pytest.raises(HTTPException) as failure:
        _run_sync(frame.to_csv(index=False).encode(), "json")
    assert failure.value.status_code == 422
    assert "alice" not in str(failure.value.detail)


def test_report_http_upload_keeps_only_metadata(monkeypatch: pytest.MonkeyPatch,
                                                 tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    import label_health.api as api
    import tempfile
    seen: list[pd.DataFrame] = []
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    caplog.set_level(logging.INFO)

    def capture(dataframe: pd.DataFrame, config: object) -> dict[str, object]:
        seen.append(dataframe)
        return {"warnings": []}

    monkeypatch.setattr(api, "run_analysis", capture)
    monkeypatch.setattr(api, "_run_report", AsyncMock(side_effect=_run_sync))
    response = client().post("/v1/label-health/analyze", files=upload(
        sample().assign(text="private-source-marker", image_data="hidden-bytes",
                        unknown_numeric=123)))
    assert response.status_code == 200 and response.json() == {"warnings": []}
    assert len(seen) == 1 and "text" not in seen[0] and "image_data" not in seen[0]
    assert "unknown_numeric" not in seen[0]
    assert "private-source-marker" not in response.text
    assert "private-source-marker" not in caplog.text
    assert not list(tmp_path.iterdir())


def test_coco_json_projection_keeps_geometry_without_media() -> None:
    records = parse_annotation_json({"categories": [{"id": 4, "name": "A"}],
        "annotations": [{"id": 10, "image_id": 2, "category_id": 4,
                         "bbox": [1, 2, 3, 4], "image_data": "raw-bytes"}]})
    clean = preprocess(records[0], AnnotatorAliases("tenant"))
    assert clean == {"label_id": "10", "item_id": "2", "category": "A",
                     "bbox": [1, 2, 3, 4]}


def test_label_studio_json_projection_drops_task_text() -> None:
    records = parse_annotation_json([{"id": 1,
        "data": {"text": "private-source", "factor_0": .8, "factor_1": .2},
        "annotations": [{"id": 3, "completed_by": "alice",
                         "verified_outcome": True,
                         "result": [{"value": {"choices": ["A"], "text": "private-source"}}]}]}])
    clean = preprocess(records[0], AnnotatorAliases("tenant"))
    assert clean["label_id"] == "1:3" and clean["category"] == "A"
    assert clean["annotator_id"] == "Annotator A1"
    assert "private-source" not in str(clean)


def test_json_http_report_accepts_coco_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    import label_health.api as api
    seen: list[pd.DataFrame] = []

    def capture(dataframe: pd.DataFrame, config: object) -> dict[str, object]:
        seen.append(dataframe)
        return {"warnings": []}

    monkeypatch.setattr(api, "run_analysis", capture)
    monkeypatch.setattr(api, "_run_report", AsyncMock(side_effect=_run_sync))
    payload = {"categories": [{"id": 1, "name": "A"}],
               "annotations": [{"id": index, "image_id": index, "category_id": 1,
                                "bbox": [1, 2, 3, 4], "image_data": "raw-bytes",
                                "factor_0": .8, "factor_1": .2,
                                "verified_outcome": True} for index in range(200)]}
    response = client().post("/v1/label-health/analyze", files={
        "file": ("annotations.json", json.dumps(payload).encode(), "application/json")})
    assert response.status_code == 200 and response.json() == {"warnings": []}
    assert len(seen) == 1 and len(seen[0]) == 200
    assert "image_data" not in seen[0] and "raw-bytes" not in response.text
