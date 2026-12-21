import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import httpx
import pytest

from tests import release_checks as checks
from tests.conftest import pytest_collection_finish as gate_before_tests


BASE = httpx.URL("https://jm.example.test/jm/")
SHA = "a" * 40
SPACE = str(UUID(int=1))
RECEIPT = str(UUID(int=2))


@pytest.mark.asyncio
@pytest.mark.parametrize("issue", ["", "sha", "overlap", "host", "redacted", "prefix", "revoked"])
async def test_preflight_checks_the_serving_snapshot(issue):
    calls = []

    def handle(request):
        if request.url.host == BASE.host:
            calls.append("usage")
            assert request.url.path == "/jm/v1/usage"
            assert request.headers["Authorization"] == "Bearer abcdefghij-dedicated"
            assert "Project-Access-Token" not in request.headers
            return httpx.Response(401 if issue == "revoked" else 200)
        assert str(request.url) == checks.RAILWAY_API
        assert request.headers["Project-Access-Token"] == "project"
        assert "Authorization" not in request.headers
        query = json.loads(request.content)
        if "projectToken" in query["query"]:
            calls.append("scope")
            data = {"projectToken": {"environmentId": "production"}}
        elif "activeDeployments" in query["query"]:
            calls.append("deployment")
            active = {"status": "SUCCESS", "id": "active", "meta": {"commitHash": "b"*40 if issue == "sha" else SHA}}
            node = {"activeDeployments": [active] * (2 if issue == "overlap" else 1),
                    "domains": {"customDomains": [{"domain": "other" if issue == "host" else BASE.host}],
                                "serviceDomains": []}}
            data = {"environment": {"serviceInstances": {"edges": [{"node": node}]}}}
        else:
            calls.append("snapshot")
            assert query["variables"] == {"id": "active"}
            value = "abcdefghij-other" if issue == "prefix" else " old , abcdefghij-dedicated "
            data = {"deploymentSnapshot": {"variablesRedacted": issue == "redacted",
                                           "variables": {"JM_RATE_LIMIT_EXEMPT_KEYS": value}}}
        return httpx.Response(200, json={"data": data})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        if issue:
            with pytest.raises(checks.CheckFailed) as error:
                await checks.preflight(client, BASE, "abcdefghij-dedicated", "project", SHA)
            assert "abcdefghij-" not in str(error.value)
        else:
            await checks.preflight(client, BASE, "abcdefghij-dedicated", "project", SHA)
    if issue in {"sha", "overlap", "host"}:
        assert calls == ["scope", "deployment"]
    elif issue in {"prefix", "redacted"}:
        assert calls == ["scope", "deployment", "snapshot"]
    else:
        assert calls == ["scope", "deployment", "snapshot", "usage"]


@pytest.mark.asyncio
@pytest.mark.parametrize("issue", ["", "quota", "lost_create", "score", "receipt", "delete", "slow_score"])
async def test_smoke_cleans_only_its_own_space(issue, monkeypatch):
    owned = {}
    other = {"id": str(UUID(int=3)), "config": {"name": "existing"}}
    calls = []
    if issue == "slow_score":
        monkeypatch.setattr(checks, "BUDGET", 0.3)
        monkeypatch.setattr(checks, "CLEANUP_RESERVE", 0.2)

    async def handle(request):
        calls.append((request.method, request.url.path))
        path = request.url.path
        if path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok"})
        assert request.headers["Authorization"] == "Bearer dedicated"
        if request.method == "DELETE":
            assert path == "/jm/v1/spaces/" + SPACE
            if issue == "delete":
                return httpx.Response(503)
            owned.clear()
            return httpx.Response(204)
        if request.method == "GET":
            return httpx.Response(200, json={"items": [other] + ([owned] if owned else [])})
        assert UUID(request.headers["Idempotency-Key"]).version == 4
        body = json.loads(request.content)
        if path.endswith("/spaces"):
            if issue == "quota":
                return httpx.Response(409)
            owned.update(id=SPACE, config=body)
            if issue == "lost_create":
                raise httpx.ReadError("response lost")
            return httpx.Response(201, json=owned)
        if path.endswith("/score"):
            if issue == "slow_score":
                await asyncio.sleep(2)
            return httpx.Response(500 if issue == "score" else 201, json={"action": "hold", "receipt_id": RECEIPT})
        assert path.endswith("/verify") and body["receipt_id"] == RECEIPT
        assert body["executed_action"] == "hold"
        return httpx.Response(200, json={"verdict": "CONFIRM", "receipt_id": SPACE if issue == "receipt" else RECEIPT})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        if issue:
            with pytest.raises((checks.CheckFailed, httpx.ReadError, TimeoutError)):
                await checks.smoke(client, BASE, "dedicated")
        else:
            await checks.smoke(client, BASE, "dedicated")
    assert bool(owned) == (issue == "delete")
    assert calls.count(("DELETE", "/jm/v1/spaces/" + SPACE)) == (0 if issue == "quota" else 1)
    if not issue:
        assert calls[-2:] == [("DELETE", "/jm/v1/spaces/" + SPACE), ("GET", "/jm/v1/spaces")]


@pytest.mark.parametrize("mode", ["remote", "collectonly", "local", "loopback", "other"])
def test_collection_gate_fails_before_remote_execution(mode, monkeypatch):
    monkeypatch.setenv("JM_TEST_BASE_URL", "http://127.0.0.1" if mode == "loopback" else str(BASE))
    verify = Mock(side_effect=checks.CheckFailed("Stale JM deployment"))
    monkeypatch.setattr(checks, "execute", verify)
    name = "test_other.py" if mode == "other" else "test_rl_deep.py"
    config = SimpleNamespace(getoption=lambda opt: (opt == "collectonly" and mode == "collectonly")
                             or (opt == "--local" and mode == "local"))
    session = SimpleNamespace(config=config, items=[SimpleNamespace(path=Path(__file__).with_name(name))])
    if mode == "remote":
        with pytest.raises(pytest.exit.Exception, match="Stale JM deployment"):
            gate_before_tests(session)
        verify.assert_called_once_with("preflight", str(BASE))
    else:
        gate_before_tests(session)
        verify.assert_not_called()


@pytest.mark.asyncio
async def test_preflight_deadline_includes_slow_control_plane(monkeypatch):
    monkeypatch.setenv("JM_TEST_API_KEY", "dedicated")
    monkeypatch.setenv("RAILWAY_TOKEN", "project")
    monkeypatch.setenv("JM_EXPECTED_COMMIT_SHA", SHA)
    monkeypatch.setattr(checks, "BUDGET", 0.1)

    async def delayed(*args, **kwargs):
        await asyncio.sleep(2)

    monkeypatch.setattr(checks, "railway", delayed)
    with pytest.raises(TimeoutError):
        await checks.run("preflight", str(BASE))
