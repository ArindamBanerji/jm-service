"""Offline contract tests for the live load harness."""
from __future__ import annotations

import asyncio
import csv
import json
import random
from pathlib import Path
from time import perf_counter

import aiohttp
import pytest

from load_tests.analysis import analyze, percentile, reconcile
from load_tests.config import LoadConfig, space_axes
from load_tests.webhook import MockWebhookReceiver


def _csv(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["timestamp_ms", "tenant_id", "space_id", "request_type",
                                                   "latency_ms", "status_code", "receipt_id", "error",
                                                   "webhook_delivery_lag_ms"])
        writer.writeheader()
        writer.writerows(rows)


def _row(kind: str, status: int, latency: float, stamp: int = 1000) -> dict[str, object]:
    return {"timestamp_ms": stamp, "tenant_id": "t1", "space_id": "s1", "request_type": kind,
            "latency_ms": latency, "status_code": status, "receipt_id": "r1" if kind == "score" else "",
            "error": "" if status < 400 else "error", "webhook_delivery_lag_ms": ""}


def test_config_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("JM_LOAD_TEST_URL", "JM_LOAD_TEST_KEY", "JM_LOAD_TEST_DURATION", "JM_LOAD_TEST_WEBHOOK_PORT",
                 "JM_LOAD_TEST_BUILDER_TENANTS"):
        monkeypatch.delenv(name, raising=False)
    config = LoadConfig.from_env()
    assert config.base_url == "http://localhost:8000"
    assert config.duration_minutes == 30
    assert config.webhook_port == 9999


def test_config_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JM_LOAD_TEST_URL", "https://example.test/")
    monkeypatch.setenv("JM_LOAD_TEST_KEY", "operator-test")
    monkeypatch.setenv("JM_LOAD_TEST_DURATION", "2")
    monkeypatch.setenv("JM_LOAD_TEST_WEBHOOK_PORT", "9901")
    monkeypatch.setenv("JM_LOAD_TEST_BUILDER_TENANTS", '{"T4":{"tenant_id":"a","key":"b"}}')
    config = LoadConfig.from_env()
    assert (config.base_url, config.operator_key, config.duration_minutes, config.webhook_port) == (
        "https://example.test", "operator-test", 2, 9901)
    assert config.builder_tenants["T4"]["tenant_id"] == "a"


@pytest.mark.parametrize("name,value", [("JM_LOAD_TEST_DURATION", "0"),
                                         ("JM_LOAD_TEST_WEBHOOK_PORT", "0"),
                                         ("JM_LOAD_TEST_BUILDER_TENANTS", "[]")])
def test_config_rejects_invalid(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        LoadConfig.from_env()


def test_space_shape_axes() -> None:
    categories, actions, factors = space_axes((5, 5, 7))
    assert (len(categories), len(actions), len(factors)) == (5, 5, 7)
    assert len(set(categories + actions + factors)) == 17


def test_percentile_interpolation() -> None:
    assert percentile([10, 20, 30, 40, 50], 0.5) == 30
    assert percentile([10, 20], 0.95) == pytest.approx(19.5)
    assert percentile([], 0.95) is None


def test_analysis_latency_errors_and_throughput(tmp_path: Path) -> None:
    path = tmp_path / "run.csv"
    _csv(path, [_row("score", 201, 50, 1000), _row("score", 201, 100, 2000),
                _row("verify", 200, 200, 3000), _row("read", 200, 20, 4000),
                _row("score", 402, 10, 5000), _row("score", 429, 10, 6000)])
    result = analyze(path, {"duration_seconds": 5})
    assert result["throughput_rps"] == pytest.approx(1.2)
    assert result["latency_ms"]["score"]["p50"] == 75
    assert result["latency_ms"]["verify"]["p95"] == 200
    assert result["errors"] == {"402": 1, "429": 1}
    assert result["checks"]["nonquota_error_rate_zero"] == "FAIL"


def test_analysis_empty_csv_is_not_a_pass(tmp_path: Path) -> None:
    path = tmp_path / "empty.csv"
    _csv(path, [])
    with pytest.raises(ValueError, match="no request rows"):
        analyze(path)


def test_reconciliation_exact_with_outbox() -> None:
    rows = [{k: str(v) for k, v in _row("score", 201, 12).items()} for _ in range(2)]
    summary = {"tenants": {"t1": {"plan": "builder", "start_scored": 5, "end_scored": 7,
                                  "outbox_delta": 2}}}
    assert reconcile(rows, summary)["t1"]["status"] == "PASS"


def test_reconciliation_unverified_without_outbox() -> None:
    rows = [{k: str(v) for k, v in _row("score", 201, 12).items()}]
    summary = {"tenants": {"t1": {"plan": "builder", "start_scored": 5, "end_scored": 6}}}
    assert reconcile(rows, summary)["t1"]["status"] == "UNVERIFIED"


@pytest.mark.asyncio
async def test_mock_webhook_accepts_and_records() -> None:
    async with MockWebhookReceiver(port=0) as receiver:
        assert receiver.bound_port is not None
        async with aiohttp.ClientSession() as client:
            response = await client.post(f"http://127.0.0.1:{receiver.bound_port}/", data=b'{"ok":true}',
                                         headers={"X-JM-Event-ID": "event-1"})
            assert response.status == 200
        events = await receiver.wait_for(1, 1)
    assert events[0].event_id == "event-1"
    assert json.loads(events[0].body) == {"ok": True}


@pytest.mark.asyncio
async def test_mock_webhook_delays_concurrent_requests() -> None:
    async with MockWebhookReceiver(port=0, delay=0.08, status=500) as receiver:
        assert receiver.bound_port is not None
        async with aiohttp.ClientSession() as client:
            started = perf_counter()
            responses = await asyncio.gather(*[
                client.post(f"http://127.0.0.1:{receiver.bound_port}/", data=b"{}") for _ in range(5)])
            elapsed = perf_counter() - started
            assert [response.status for response in responses] == [500] * 5
            assert 0.08 <= elapsed < 0.6
        assert len(await receiver.wait_for(5, 1)) == 5


def test_request_mix_distribution() -> None:
    from load_tests.scenarios.sustained import choose_request_type

    rng = random.Random(42)
    counts = {kind: 0 for kind in ("score", "read", "verify")}
    for _ in range(10000):
        counts[choose_request_type(rng)] += 1
    assert 6800 <= counts["score"] <= 7200
    assert 1800 <= counts["read"] <= 2200
    assert 800 <= counts["verify"] <= 1200


def test_csv_writer_roundtrip(tmp_path: Path) -> None:
    from load_tests.scenarios.sustained import write_csv

    path = tmp_path / "sustained.csv"
    write_csv(path, [_row("score", 201, 7.5)])
    with path.open(newline="", encoding="utf-8") as stream:
        records = list(csv.DictReader(stream))
    assert len(records) == 1
    assert records[0]["status_code"] == "201"
    assert records[0]["request_type"] == "score"


def test_stress_scenario_inventory() -> None:
    from load_tests.scenarios.stress import MANUAL, SCENARIOS, STEPS

    assert set(SCENARIOS) == {"S1", "S2", "S3", "S4", "S5", "S8", "S11", "S12"}
    assert set(MANUAL) == {"S6", "S7", "S9", "S10"}
    assert set(STEPS) == set(SCENARIOS) | set(MANUAL)
    assert all(len(STEPS[name]) == 4 for name in STEPS)


@pytest.mark.asyncio
async def test_stress_manual_steps_need_no_server() -> None:
    from load_tests.scenarios.stress import run_stress

    result = await run_stress(LoadConfig(), ["S6", "S7", "S9", "S10"])
    assert [item["scenario"] for item in result] == ["S6", "S7", "S9", "S10"]
    assert all(item["status"] == "MANUAL" for item in result)
    assert all(item.get("setup") and item.get("teardown") for item in result)


@pytest.mark.asyncio
async def test_stress_dispatch_and_teardown_record(monkeypatch: pytest.MonkeyPatch) -> None:
    from load_tests.scenarios import stress

    async def probe(_config: LoadConfig) -> dict[str, object]:
        return {"scenario": "S1", "status": "PASS", "detail": "probe", "teardown": "done"}

    monkeypatch.setitem(stress.SCENARIOS, "S1", probe)
    result = await stress.run_stress(LoadConfig(), ["S1"])
    assert len(result) == 1
    assert result[0]["status"] == "PASS"
    assert result[0]["teardown"] == "done"


@pytest.mark.asyncio
async def test_stress_reports_missing_prerequisite(monkeypatch: pytest.MonkeyPatch) -> None:
    from load_tests.scenarios import stress

    async def blocked(_config: LoadConfig) -> dict[str, object]:
        raise stress.Blocked("activated Builder required")

    monkeypatch.setitem(stress.SCENARIOS, "S3", blocked)
    result = await stress.run_stress(LoadConfig(), ["S3"])
    assert result[0]["status"] == "BLOCKED"
    assert "Builder" in str(result[0]["detail"])
