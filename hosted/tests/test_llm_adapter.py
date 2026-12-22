"""Structured extraction, independent plausibility rating and live scan admission."""

import asyncio
import json
from typing import Any

import httpx
import pytest
from sqlalchemy import create_engine, func, select
from jm_hosted.db.models import brain_scan_budget, expertise_scans

from jm_hosted.scoring.external_adapters import LLMExtractor
from jm_hosted.scoring.extractor_adapters import ExtractorInfo, Rows
from jm_hosted.scoring.expertise_extraction import FieldValue
from tests.test_brain_engine import queued_pilot as queued_pilot
from tests.test_extractor_registry import Registry, registry as registry
from tests.test_expertise_scan import Pilot
from tests.test_webhook_adapter import ROWS, RESULT, delayed, response, transport


def llm() -> LLMExtractor:
    return LLMExtractor(
        ExtractorInfo(name="remote", version="1.0.0", kind="llm", formats=("text",)),
        model="test-model",
        token="fixture",
        destination="https://93.184.216.34/chat",
        source=["synthetic-marker; risk=30%"],
        factors=("risk",),
    )


def completions(
    monkeypatch: pytest.MonkeyPatch, result: Any = RESULT
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def answer(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        calls.append(body)
        value = result if len(calls) == 1 else {"scores": [0.9]}
        return response(
            json.dumps(
                {
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {"content": json.dumps(value)},
                        }
                    ]
                }
            ).encode()
        )

    transport(monkeypatch, answer)
    return calls


def test_llm_extract_structured_output(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = completions(monkeypatch)
    ext = llm()
    assert asyncio.run(ext.extract(ROWS)) == list(ROWS)
    assert all(c["response_format"]["json_schema"]["strict"] for c in calls)
    assert ext.confidence == (0.9,) and not ext.supports("structured")


def test_llm_source_in_user_message_not_system(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = completions(monkeypatch)
    asyncio.run(llm().extract(ROWS))
    system, user = calls[0]["messages"]
    assert "synthetic-marker" not in system["content"] and system["role"] == "system"
    assert "synthetic-marker" in user["content"] and user["role"] == "user"


def test_llm_confidence_separate_call(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = completions(monkeypatch)
    asyncio.run(llm().extract(ROWS))
    assert [c["response_format"]["json_schema"]["name"] for c in calls] == [
        "ExtractorResult",
        "Confidence",
    ]


def test_llm_confidence_no_source_document(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = completions(monkeypatch)
    asyncio.run(llm().extract(ROWS))
    assert "synthetic-marker" not in json.dumps(calls[1])
    assert json.loads(calls[1]["messages"][1]["content"]) == [
        RESULT["candidates"][0]["fields"]
    ]


def test_llm_identical_values_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    rows: Rows = ((FieldValue("a", 0.5, "ratio"), FieldValue("b", 50, "percent")),)
    completions(
        monkeypatch,
        {"candidates": [{"locator": 0, "fields": [vars(v) for v in rows[0]]}]},
    )
    ext = llm()
    asyncio.run(ext.extract(rows))
    assert ext.uniform == (True,)


def test_llm_invalid_api_key_health_unhealthy(monkeypatch: pytest.MonkeyPatch) -> None:
    transport(monkeypatch, lambda req: response(b"secret error", 401))
    h = asyncio.run(llm().health())
    assert not h.ok and h.error == "Destination unavailable"


def test_llm_structured_output_parse_error(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = completions(monkeypatch, {"unexpected": []})
    with pytest.raises(ValueError):
        asyncio.run(llm().extract(ROWS))
    assert len(calls) == 1


def test_llm_timeout_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = llm()
    adapter.timeout_seconds = 1
    transport(monkeypatch, delayed)
    with pytest.raises(TimeoutError):
        asyncio.run(adapter.extract(ROWS))


@pytest.fixture
def pilot(queued_pilot: Pilot) -> Pilot:
    return queued_pilot


def registered_source(pilot: Pilot, registry: Registry) -> dict[str, Any]:
    registry.cfg.update(kind="llm", formats=["text"], model="fixture")
    registration = registry.register()
    registry.provision()
    pilot.bundle.update(
        extractor="remote",
        registration_id=registration["registration_id"],
        registration_revision=2,
        provider_region="us",
        provider_retention_days=0,
    )
    return {
        **pilot.body(),
        "extractor": "remote",
        "input": {
            "kind": "text",
            "entity_id": pilot.d.eid,
            "category": "claims",
            "text": "risk=0.3 ratio",
        },
    }


def used(pilot: Pilot) -> int:
    assert pilot.d.url
    db = create_engine(pilot.d.url)
    try:
        with db.connect() as conn:
            return int(
                conn.execute(
                    select(brain_scan_budget.c.used).filter_by(tenant_id=pilot.d.tenant)
                ).scalar_one()
            )
    finally:
        db.dispose()


def test_llm_non_finite_values_rejected(
    pilot: Pilot, registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = registered_source(pilot, registry)
    bad = {
        "candidates": [
            {
                "locator": 0,
                "fields": [{"name": "risk", "unit": "ratio", "value": float("nan")}],
            }
        ]
    }
    calls = completions(monkeypatch, bad)
    result = pilot.send(source)
    assert result.status_code == 503 and len(calls) == 1
    assert pilot.stored()[0]["payload"] is None and used(pilot) == 1
    assert pilot.send(source).status_code == 503  # A new request key still refers to the dispatched attempt.
    assert len(calls) == used(pilot) == 1


def test_llm_graduated_entity_rejected(
    pilot: Pilot, registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = registered_source(pilot, registry)
    for _ in range(5):
        pilot.d.final(pilot.d.score())
    # Registration calibration follows the new primary scorer revision.
    pilot.bundle["scorer_revision"] = pilot.d.client.get(
        "/v1/spaces", headers=pilot.d.headers
    ).json()["items"][0]["revision"]
    calls = completions(monkeypatch)
    result = pilot.scan(source)
    assert len(calls) == 2 and result["reason_counts"] == {"established_entity": 1}
    assert not result["items"][0]["actionable"] and used(pilot) == 2


def test_inline_registered_llm_replays_once(
    pilot: Pilot, registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = registered_source(pilot, registry)
    state = pilot.d.state
    assert pilot.d.client.portal
    pilot.d.client.portal.call(state.brain_engine.stop)
    monkeypatch.setattr(
        state,
        "settings",
        state.settings.model_copy(update={"brain_engine_enabled": False}),
    )
    calls = completions(monkeypatch)
    first, second = pilot.scan(body), pilot.scan(body)
    assert first["items"][0]["actionable"] and first == second
    assert len(calls) == 2
    assert pilot.d.url
    engine = create_engine(pilot.d.url)
    try:
        with engine.connect() as conn:
            assert conn.scalar(select(func.count()).select_from(expertise_scans).filter_by(tenant_id=pilot.d.tenant)) == 1
            assert conn.scalar(select(brain_scan_budget.c.used).filter_by(tenant_id=pilot.d.tenant)) is None
    finally:
        engine.dispose()
