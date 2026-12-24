import logging
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from jm_hosted import email
from jm_hosted.routers import register


def test_dev_welcome(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.delenv("JM_SMTP_URL", raising=False)
    with caplog.at_level(logging.INFO):
        email.send_welcome("demo@example.com", "0123456789…abcd", "tenant-a")
    for item in ("Welcome", "0123456789…abcd", "tenant-a", "/jm/docs/quickstart", "/jm/brain/", "/terms", "/privacy"):
        assert item in caplog.text


@pytest.mark.parametrize("scheme", ["smtp", "smtps"])
def test_smtp_message(monkeypatch: pytest.MonkeyPatch, scheme: str) -> None:
    monkeypatch.setenv("JM_SMTP_URL", scheme + "://user:p%40ss@relay.example.com")
    monkeypatch.setattr(email, "no_egress", lambda: False)
    relay = MagicMock()
    monkeypatch.setattr(email.smtplib, "SMTP" if scheme == "smtp" else "SMTP_SSL", lambda *a, **kw: relay)
    email.send_welcome("a@example.com", "masked", "tenant")
    relay.login.assert_called_once_with("user", "p@ss")
    assert relay.starttls.called == (scheme == "smtp")
    msg = relay.send_message.call_args.args[0]
    assert msg["To"] == "a@example.com"
    assert msg.get_body(("plain",)) and msg.get_body(("html",))


def test_registration_survives_delivery_failure(monkeypatch: pytest.MonkeyPatch, db_client: TestClient) -> None:
    sender = MagicMock(side_effect=OSError("unavailable"))
    monkeypatch.setattr(register, "send_welcome", sender)
    response = db_client.post("/register", json={"email":"new@example.com"})
    assert response.status_code == 201
    data = response.json()
    key = data["api_key"]
    sender.assert_called_once_with("new@example.com", key[:10]+"…"+key[-4:], data["tenant_id"])
    assert db_client.get("/v1/usage", headers={"X-API-Key":key}).status_code == 200


def test_quickstart_link_is_public(db_client: TestClient) -> None:
    response = db_client.get("/docs/quickstart", follow_redirects=False)
    assert response.is_redirect and response.headers["location"] == "/docs/quickstart.html"
