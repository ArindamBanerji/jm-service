"""Public Explorer signup and single-use mailbox recovery."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from dakshineshwari_common.auth import hash_key
from sqlalchemy import func, select, update

from jm_hosted.db.models import api_keys, tenants
from jm_hosted import email as mail
from jm_hosted.routers import auth


def _mail(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "mock-resend")
    keys: list[tuple[str, str]] = []
    tokens: list[tuple[str, str]] = []
    async def registration(recipient: str, key: str) -> bool:
        keys.append((recipient, key))
        return True
    async def recovery(recipient: str, token: str) -> bool:
        tokens.append((recipient, token))
        return True
    monkeypatch.setattr(auth, "send_registration_key", registration)
    monkeypatch.setattr(auth, "send_recovery_token", recovery)
    return keys, tokens


def test_register_creates_free_and_emails_hashed_key(db_client, monkeypatch, caplog) -> None:
    keys, _ = _mail(monkeypatch)
    response = db_client.post("/v1/auth/register", json={"email": "  User@Example.COM  "})
    assert response.status_code == 201, response.text
    tid = response.json()["tenant_id"]
    assert response.json()["message"] == "API key sent to email"
    assert keys[0][0] == "user@example.com" and len(keys[0][1]) >= 40
    async def stored():
        async with db_client.app.state.store.sessions() as session:
            tenant = (await session.execute(select(tenants).where(tenants.c.id == tid))).mappings().one()
            key = (await session.execute(select(api_keys).where(api_keys.c.tenant_id == tid))).mappings().one()
            return tenant, key
    tenant, key = asyncio.run(stored())
    assert tenant["email"] == "user@example.com" and tenant["zdr"] is False
    assert key["key_hash"] == hash_key(keys[0][1], "test-pepper-12345")
    assert keys[0][1] not in str(dict(key))
    assert all(keys[0][1] not in record.message for record in caplog.records)
    assert db_client.get("/v1/spaces", headers={"Authorization": "Bearer " + keys[0][1]}).status_code == 200


def test_duplicate_register_reuses_tenant_without_new_key(db_client, monkeypatch) -> None:
    keys, _ = _mail(monkeypatch)
    first = db_client.post("/v1/auth/register", json={"email": "repeat@example.com"})
    second = db_client.post("/v1/auth/register", json={"email": "REPEAT@example.com"})
    assert first.status_code == 201 and second.status_code == 200
    assert second.json()["tenant_id"] == first.json()["tenant_id"]
    assert len(keys) == 1
    async def count() -> int:
        async with db_client.app.state.store.sessions() as session:
            return (await session.execute(select(func.count()).select_from(api_keys).where(
                api_keys.c.tenant_id == first.json()["tenant_id"]))).scalar_one()
    assert asyncio.run(count()) == 1


def test_invalid_registration_email_is_422(db_client, monkeypatch) -> None:
    _mail(monkeypatch)
    assert db_client.post("/v1/auth/register", json={"email": "not-an-email"}).status_code == 422


def test_registration_requires_mail_transport_before_creating_tenant(db_client, monkeypatch) -> None:
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    response = db_client.post("/v1/auth/register", json={"email": "no-mail@example.com"})
    assert response.status_code == 503
    async def count() -> int:
        async with db_client.app.state.store.sessions() as session:
            return (await session.execute(select(func.count()).select_from(tenants).where(
                tenants.c.email == "no-mail@example.com"))).scalar_one()
    assert asyncio.run(count()) == 0


def test_registration_rate_limit_is_ten_per_minute(db_client, monkeypatch) -> None:
    _mail(monkeypatch)
    email = "limited@example.com"
    assert db_client.post("/v1/auth/register", json={"email": email}).status_code == 201
    for _ in range(9):
        assert db_client.post("/v1/auth/register", json={"email": email}).status_code == 200
    blocked = db_client.post("/v1/auth/register", json={"email": email})
    assert blocked.status_code == 429 and blocked.headers["Retry-After"] == "60"


def test_recovery_known_mailbox_sends_hashed_expiring_token(db_client, monkeypatch) -> None:
    _, tokens = _mail(monkeypatch)
    db_client.post("/v1/auth/register", json={"email": "recover@example.com"})
    response = db_client.post("/v1/auth/recover", json={"email": "recover@example.com"})
    assert response.status_code == 200 and response.json() == {"message": "Recovery email sent"}
    assert tokens[0][0] == "recover@example.com"
    async def stored():
        async with db_client.app.state.store.sessions() as session:
            return (await session.execute(select(tenants.c.recovery_token_hash,
                tenants.c.recovery_token_expires).where(tenants.c.email == "recover@example.com"))).one()
    row = asyncio.run(stored())
    assert row.recovery_token_hash == hash_key(tokens[0][1], "test-pepper-12345")
    assert tokens[0][1] != row.recovery_token_hash and row.recovery_token_expires is not None


def test_recovery_unknown_mailbox_has_same_response(db_client, monkeypatch) -> None:
    _, tokens = _mail(monkeypatch)
    response = db_client.post("/v1/auth/recover", json={"email": "unknown@example.com"})
    assert response.status_code == 200 and response.json() == {"message": "Recovery email sent"}
    assert tokens == []


def test_recovery_rotates_and_revokes_old_key(db_client, monkeypatch) -> None:
    keys, tokens = _mail(monkeypatch)
    registered = db_client.post("/v1/auth/register", json={"email": "rotate@example.com"})
    tid = registered.json()["tenant_id"]
    assert db_client.post("/v1/auth/recover", json={"email": "rotate@example.com"}).status_code == 200
    confirmed = db_client.post("/v1/auth/recover/confirm",
        json={"email": "rotate@example.com", "token": tokens[0][1]})
    assert confirmed.status_code == 200 and confirmed.json()["tenant_id"] == tid
    new_key = confirmed.json()["api_key"]
    assert new_key != keys[0][1]
    assert db_client.get("/v1/spaces", headers={"Authorization": "Bearer " + keys[0][1]}).status_code == 401
    assert db_client.get("/v1/spaces", headers={"Authorization": "Bearer " + new_key}).status_code == 200
    assert db_client.post("/v1/auth/recover/confirm",
        json={"email": "rotate@example.com", "token": tokens[0][1]}).status_code == 400


def test_expired_or_invalid_recovery_token_is_400(db_client, monkeypatch) -> None:
    _, tokens = _mail(monkeypatch)
    db_client.post("/v1/auth/register", json={"email": "expired@example.com"})
    db_client.post("/v1/auth/recover", json={"email": "expired@example.com"})
    assert db_client.post("/v1/auth/recover/confirm",
        json={"email": "expired@example.com", "token": "wrong"}).status_code == 400
    async def expire() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(tenants).where(tenants.c.email == "expired@example.com")
                .values(recovery_token_expires=datetime.now(timezone.utc) - timedelta(seconds=1)))
    asyncio.run(expire())
    assert db_client.post("/v1/auth/recover/confirm",
        json={"email": "expired@example.com", "token": tokens[0][1]}).status_code == 400


def test_recovery_and_confirm_have_five_per_minute_limits(db_client, monkeypatch) -> None:
    _mail(monkeypatch)
    for _ in range(5):
        assert db_client.post("/v1/auth/recover", json={"email": "nobody@example.com"}).status_code == 200
    assert db_client.post("/v1/auth/recover", json={"email": "nobody@example.com"}).status_code == 429
    for _ in range(5):
        assert db_client.post("/v1/auth/recover/confirm",
            json={"email": "nobody@example.com", "token": "bad"}).status_code == 400
    assert db_client.post("/v1/auth/recover/confirm",
        json={"email": "nobody@example.com", "token": "bad"}).status_code == 429


def test_failed_registration_email_revokes_key_and_retry_resends(db_client, monkeypatch) -> None:
    _mail(monkeypatch)
    async def fail(_: str, __: str) -> bool:
        return False
    monkeypatch.setattr(auth, "send_registration_key", fail)
    failed = db_client.post("/v1/auth/register", json={"email": "retry@example.com"})
    assert failed.status_code == 503
    async def state():
        async with db_client.app.state.store.sessions() as session:
            tenant = (await session.execute(select(tenants.c.id).where(
                tenants.c.email == "retry@example.com"))).scalar_one()
            active = (await session.execute(select(func.count()).select_from(api_keys).where(
                api_keys.c.tenant_id == tenant, api_keys.c.revoked_at.is_(None)))).scalar_one()
            return tenant, active
    tid, active = asyncio.run(state())
    assert active == 0
    keys, _ = _mail(monkeypatch)
    retry = db_client.post("/v1/auth/register", json={"email": "retry@example.com"})
    assert retry.status_code == 200 and retry.json()["tenant_id"] == tid
    assert len(keys) == 1


def test_mail_templates_are_plain_and_product_specific(monkeypatch) -> None:
    sent: list[tuple[str, str, str]] = []
    async def capture(recipient: str, subject: str, body: str) -> bool:
        sent.append((recipient, subject, body))
        return True
    monkeypatch.setattr(mail, "send_email", capture)
    assert asyncio.run(mail.send_registration_key("to@example.com", "key-secret"))
    assert asyncio.run(mail.send_recovery_token("to@example.com", "token-secret"))
    assert sent[0][1] == "Your jm-service API key" and "key-secret" in sent[0][2]
    assert sent[1][1] == "Reset your jm-service API key" and "token-secret" in sent[1][2]
