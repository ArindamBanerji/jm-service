from __future__ import annotations

import json
import secrets

import httpx
import pytest

from fixtures.common import Api, CODES, DemoError


def test_all_scenarios_and_summary(report):
    assert set(report["scenarios"]) == set(CODES)
    assert report["summary"]["passed"] == sum(x["status"] == "pass" for x in report["scenarios"].values()) == 6
    assert report["summary"]["failed"] == 0
    assert report["run_at"] and report["base_url"]


def test_live_local_runtime(report):
    assert report["summary"]["total_duration"] < 180


@pytest.mark.parametrize("code", CODES)
def test_report_evidence(report, code):
    result = report["scenarios"][code]
    assert result["pre_score"]["receipt_id"] != result["post_score"]["receipt_id"]
    assert result["duration_seconds"] > 0
    assert set(result["spaces"]) == set(result["gates"]["initial"])
    assert all("signal" in row and "theta" in row for row in result["conservation"])
    assert len(result["conservation"]) == sum(result["verified"].values())


def test_transfer_receipts(report):
    result = report["scenarios"]["eb01"]
    assert result["transfer"]["centroids"] == 9
    assert result["transfer"]["recipient_gate"] == "CLOSED"
    assert result["transfer"]["donor_score"]["ranked"] == result["post_score"]["ranked"]
    assert result["post_score"]["tier"] == "SHADOW"
    assert any(t["from"] == "CLOSED" and t["to"] == "OPEN" for t in result["gate_transitions"])


def test_policy_routing(report):
    result = report["scenarios"]["eb02"]
    assert all(route["score"]["routed_space_id"] == result["spaces"][role] for role, route in result["routes"].items())
    assert result["verified"]["old_policy"] == 50


def test_verified_chain(report):
    result = report["scenarios"]["eb03"]
    trace = result["propagation"]
    assert trace["event"]["receipt_id"] == trace["verified"]["receipt_id"]
    assert trace["event"]["factors_written"] == trace["ap_score"]["propagated_factors"]
    assert trace["event"]["target_space_id"] == result["spaces"]["ap"]
    assert result["entity_link"]["metadata"]["relationship"] == "supplies"


def test_real_cohort_alert(report):
    result = report["scenarios"]["eb06"]
    alert = result["cohort_alerts"][0]
    assert alert["agent_id"] == result["cohorts"]["rep_003"]["group_key"]
    assert (alert["baseline_value"], alert["current_value"]) == (.9, .7)
    assert result["aggregate_accuracy"] > .85


def test_single_scenario_screenshots_and_cleanup(cli, api, tmp_path):
    dest = tmp_path / "report.json"
    done = cli("scenario_runner.py", "--scenarios", "eb04", "--output", dest, "--screenshots", "--cleanup", cwd=tmp_path)
    result = json.loads(dest.read_text())["scenarios"]
    assert done.returncode == 0, result["eb04"].get("error")
    assert set(result) == {"eb04"}
    assert result["eb04"]["cleaned_up"]
    assert set(result["eb04"]["spaces"].values()).isdisjoint(s["id"] for s in api.pages("/spaces"))
    for path in result["eb04"]["screenshots"]:
        assert (tmp_path / path).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_unreachable_target(cli, tmp_path):
    dest = tmp_path / "failure.json"
    result = cli("scenario_runner.py", "--scenarios", "eb05,eb06", "--output", dest, base="http://127.0.0.1:1")
    report = json.loads(dest.read_text())
    assert result.returncode == 1 and "Traceback" not in result.stderr
    assert report["summary"]["failed"] == 2
    assert all(r["error"] for r in report["scenarios"].values())


def test_rate_limit_retry_preserves_operation(monkeypatch):
    attempts, sleeps = [], []
    def handler(req):
        attempts.append(req.headers["Idempotency-Key"])
        return httpx.Response(429 if len(attempts) == 1 else 201, json={"ok": True})
    client = Api("http://test/v1", secrets.token_hex(16))
    client.http.close()
    monkeypatch.setattr("fixtures.common.time.sleep", sleeps.append)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client.http:
        assert client.call("POST", "/spaces", {}) == {"ok": True}
    assert attempts[0] == attempts[1] and sleeps == [.1]


def test_auth_error_is_reported_and_no_key_leaks(live):
    from scenario_runner import run
    key = secrets.token_hex(24)
    value = run(live[0], key, ["eb04"])
    assert value["summary"]["failed"] == 1
    assert "401" in value["scenarios"]["eb04"]["error"]
    assert key not in json.dumps(value)
