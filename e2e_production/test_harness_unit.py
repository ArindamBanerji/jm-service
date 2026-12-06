"""Offline contract checks for the production harness; no live HTTP calls."""
from __future__ import annotations

import httpx

from e2e_production.harness import E2EHarness


def test_combined_app_paths_and_headers(monkeypatch) -> None:
    seen: list[tuple[str, str | None]] = []

    def reply(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("Authorization")))
        return httpx.Response(200, json={"status": "ok"})

    monkeypatch.setenv("JM_API_KEY", "test-jm-key")
    monkeypatch.setenv("OPERATOR_TOKEN", "test-operator")
    monkeypatch.delenv("DLJ_ADMIN_KEY", raising=False)
    client = httpx.Client(transport=httpx.MockTransport(reply))
    h = E2EHarness("paths", "https://example.test/", client=client)
    try:
        h.jm_get("/health")
        h.jm_get("/v1/usage")
        h.jm_operator_post("/v1/admin/set-tier", {"tenant_id": "x", "plan": "pro"})
        h.jm_delete("/v1/spaces/test")
        h.dlj_get("/v1/health")
    finally:
        h.close()
    assert seen == [
        ("https://example.test/jm/health", "Bearer test-jm-key"),
        ("https://example.test/jm/v1/usage", "Bearer test-jm-key"),
        ("https://example.test/jm/v1/admin/set-tier", "Bearer test-operator"),
        ("https://example.test/jm/v1/spaces/test", "Bearer test-jm-key"),
        ("https://example.test/v1/health", None),
    ]


def test_failed_status_does_not_log_response_body(capsys) -> None:
    h = E2EHarness("redaction", "https://example.test")
    try:
        response = httpx.Response(401, text="secret-api-key")
        assert not h.assert_status("Auth", response, 200)
        assert h.exit_code() == 1
        assert "secret-api-key" not in capsys.readouterr().out
    finally:
        h.close()
