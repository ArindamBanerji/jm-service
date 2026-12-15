from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from dakshineshwari_common import audit, auth, pii_validator, tenant
from dakshineshwari_common.billing import paddle


class Keys:
    def __init__(self, pepper: str, tenant_id: str) -> None:
        self.pepper = pepper
        self.tenant_id = tenant_id
        self.rows: dict[str, dict[str, Any]] = {}

    async def key_by_hash(self, key_hash: str) -> dict[str, Any] | None:
        return self.rows.get(key_hash)

    def add(self, token: str, role: str = "owner") -> None:
        self.rows[auth.hash_key(token, self.pepper)] = {
            "id": "key-1", "tenant_id": self.tenant_id, "role": role, "revoked_at": None}


class Events:
    def __init__(self) -> None:
        self.events: dict[str, dict[str, Any]] = {}

    async def insert_billing_event(self, event_id: str, event: dict[str, Any]) -> bool:
        if event_id in self.events:
            return False
        self.events[event_id] = event
        return True


class Chain:
    def __init__(self, tenant_id: str) -> None:
        self.tenant_id = tenant_id
        self.rows: list[audit.AuditRecord] = []

    async def lock_tenant(self, tenant_id: str) -> bool:
        return tenant_id == self.tenant_id

    async def latest(self, tenant_id: str) -> audit.AuditRecord | None:
        return self.rows[-1] if tenant_id == self.tenant_id and self.rows else None

    async def insert(self, record: audit.AuditRecord) -> None:
        self.rows.append(record)

    async def entries(self, tenant_id: str, start_seq: int) -> list[audit.AuditRecord]:
        return [row for row in self.rows if row.tenant_id == tenant_id and row.seq >= start_seq]


class Tenants:
    def __init__(self) -> None:
        self.owner_hash = ""
        self.revoked = False
        self.suspended = False
        self.deleted = False
        self.purges = 0

    async def provision_tenant(self, email: str, zdr: bool, owner_key_hash: str) -> str:
        assert email == "owner@dlj.test" and not zdr
        self.owner_hash = owner_key_hash
        return "dlj-tenant"

    async def create_key(self, tenant_id: str, key_hash: str, role: str) -> str:
        assert tenant_id == "dlj-tenant" and role == "owner" and key_hash
        return "key-2"

    async def revoke_key(self, tenant_id: str, key_id: str) -> bool:
        self.revoked = tenant_id == "dlj-tenant" and key_id == "key-2"
        return self.revoked

    async def suspend(self, tenant_id: str) -> None:
        self.suspended = tenant_id == "dlj-tenant"

    async def delete(self, tenant_id: str) -> None:
        self.deleted = tenant_id == "dlj-tenant"

    async def run_purge(self, tenant_id: str) -> bool:
        self.purges += 1
        return self.deleted and tenant_id == "dlj-tenant"


def test_pii_validator_matches_shared_contract() -> None:
    violations = pii_validator.validate_no_pii({"reference": {"reference_tags": ["4111 1111 1111 1111"]}})
    assert [(v.field, v.rule) for v in violations] == [("reference.reference_tags[0]", "card")]
    assert not pii_validator.validate_fields({"reference": {"reference_id": "case-123"}})


def test_auth_uses_injected_key_repositories_and_secrets() -> None:
    async def run() -> None:
        dlj = Keys("dlj-pepper", "dlj-tenant")
        jm = Keys("jm-pepper", "jm-tenant")
        dlj.add("same-token")
        jm.add("same-token", "scorer")
        dlj_user = await auth.resolve_principal("Bearer same-token", dlj.pepper, dlj)
        assert dlj_user is not None and dlj_user.tenant_id == "dlj-tenant"
        jm_user = await auth.resolve_principal("Bearer same-token", jm.pepper, jm)
        assert jm_user is not None and jm_user.role == "scorer"
        assert auth.hash_key("same-token", dlj.pepper) != auth.hash_key("same-token", jm.pepper)
        dlj.rows[auth.hash_key("same-token", dlj.pepper)]["revoked_at"] = "now"
        assert await auth.resolve_principal("Bearer same-token", dlj.pepper, dlj) is None
    asyncio.run(run())


def test_paddle_signature_and_event_dedup_use_injected_store() -> None:
    event = {"event_id": "evt-1", "event_type": "subscription.activated",
             "occurred_at": datetime.now(timezone.utc).isoformat(), "data": {"id": "sub-1"}}
    raw = json.dumps(event, separators=(",", ":")).encode()
    stamp = int(time.time())
    secret = "dlj-webhook-secret"
    signature = hmac.new(secret.encode(), f"{stamp}:".encode() + raw, hashlib.sha256).hexdigest()
    header = f"ts={stamp};h1={signature}"
    assert paddle.verify_signature(raw, header, secret)
    assert not paddle.verify_signature(raw + b" ", header, secret)
    async def run() -> None:
        repo = Events()
        assert await paddle.ingest(repo, event)
        assert not await paddle.ingest(repo, event)
        assert list(repo.events) == ["evt-1"]
    asyncio.run(run())


def test_audit_chain_uses_injected_store_and_detects_tamper() -> None:
    async def run() -> None:
        store = Chain("dlj-tenant")
        head1 = await audit.append(store, "dlj-tenant", "STARTER_PAYMENT", object_id="opaque-1")
        head2 = await audit.append(store, "dlj-tenant", "KEY_REVOKE", object_id="opaque-2")
        assert await audit.verify(store, "dlj-tenant", expected_head=head2)
        assert await audit.verify(store, "dlj-tenant", start_seq=2, previous_digest=head1)
        store.rows[0] = replace(store.rows[0], object_id="tampered")
        assert not await audit.verify(store, "dlj-tenant")
    asyncio.run(run())


def test_tenant_coordinator_uses_product_store() -> None:
    async def run() -> None:
        store = Tenants()
        key_hash = auth.hash_key("owner-token", "dlj-pepper")
        assert await tenant.create_tenant(store, "owner@dlj.test", False, key_hash) == "dlj-tenant"
        assert store.owner_hash == key_hash
        assert await tenant.create_key(store, "dlj-tenant", key_hash, "owner") == "key-2"
        assert await tenant.revoke_key(store, "dlj-tenant", "key-2")
        await tenant.suspend_tenant(store, "dlj-tenant")
        await tenant.delete_tenant(store, "dlj-tenant")
        assert await tenant.run_purge(store, "dlj-tenant") and store.purges == 1
    asyncio.run(run())


def test_dlj_fixed_price_stays_outside_shared_jm_usage_math() -> None:
    dlj_starter = Decimal("19.00")
    jm_unit = Decimal("0.005")
    assert paddle.split_cents(dlj_starter) == (1900, Decimal("0.00"))
    assert paddle.split_cents(jm_unit * 3) == (1, Decimal("0.005"))
    assert paddle.money("19.00") == dlj_starter


def test_clean_process_imports_all_common_modules_without_jm() -> None:
    script = ("import sys; import dakshineshwari_common.auth, dakshineshwari_common.tenant, "
              "dakshineshwari_common.pii_validator, dakshineshwari_common.audit, "
              "dakshineshwari_common.billing.paddle; "
              "assert not any(name == 'jm_hosted' or name.startswith('jm_hosted.') "
              "for name in sys.modules)")
    result = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
