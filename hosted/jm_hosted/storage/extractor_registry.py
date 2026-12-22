"""Tenant-owned extractor registry. The authenticated intake transaction fixes its space scope."""

from __future__ import annotations

from collections import OrderedDict
from datetime import date
from time import monotonic
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import Field, SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from jm_hosted.db.models import (
    expertise_capacity,
    expertise_scans,
    extractor_credentials as credentials,
    extractor_registrations as registrations,
)
from jm_hosted.middleware.errors import RateLimited
from jm_hosted.models import Wire
from jm_hosted.routers.expertise_policy import access
from jm_hosted.safety.extractor_credentials import (
    Binding,
    CredentialUnavailable,
    decrypt,
    encrypt,
)
from jm_hosted.scoring.external_adapters import Plugin, LLMExtractor, WebhookExtractor
from jm_hosted.scoring.extractor_adapters import (
    BUILTINS,
    ExtractorHealth,
    ExtractorInfo,
    ExtractorProtocol,
    Format,
)
from jm_hosted.storage.expertise_intake import Intake
from jm_hosted.timing import server_now

PluginName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]


class Registration(Wire):
    name: PluginName
    kind: Literal["llm", "webhook"]
    version: str = Field(pattern=r"^[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}$")
    formats: list[Format] = Field(min_length=1, max_length=3)
    destination: str = Field(max_length=2048)
    credential_ref: UUID
    source_refs: list[UUID] = Field(min_length=1, max_length=100)
    region: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    retention_days: Literal[0]
    timeout_seconds: int = Field(5, ge=1, le=60)
    expected_revision: int = Field(0, ge=0)
    model: str | None = Field(None, pattern=r"^[a-zA-Z0-9_./:-]{1,128}$")


class Provision(Wire):
    credential_ref: UUID
    expected_revision: int = Field(ge=1)
    value: SecretStr = Field(min_length=1, max_length=8192)


def info(row: dict[str, Any]) -> ExtractorInfo:
    cfg = row["config_json"]
    return ExtractorInfo(
        name=row["name"],
        version=cfg["version"],
        kind=cfg["kind"],
        formats=cfg["formats"],
        revision=row["revision"],
        registration_id=row["id"],
    )


class ExtractorRegistry:
    _built_in = BUILTINS

    def __init__(self, store: Intake):
        self.store = store

    def authorize(self, tenant_id: str) -> None:
        if tenant_id != self.store.tenant:
            raise HTTPException(404, "Extractor not found")

    async def registration(self, name: str) -> dict[str, Any]:
        row = await self.store.first(registrations, name=name, enabled=True)
        if not row or str(self.store.space.id) not in row["approved_spaces"]:
            raise HTTPException(404, "Extractor not found")
        return row

    def binding(self, row: dict[str, Any]) -> Binding:
        cfg = row["config_json"]
        return Binding(
            self.store.tenant,
            str(self.store.space.id),
            row["id"],
            cfg["kind"],
            cfg["destination"],
            cfg["credential_ref"],
        )

    async def get(self, name: str, tenant_id: str) -> ExtractorProtocol | None:
        self.authorize(tenant_id)
        if name == "deterministic-v1":
            name = "deterministic"
        if name in self._built_in:
            return self._built_in[name]
        row = await self.store.first(registrations, name=name, enabled=True)
        if not row or str(self.store.space.id) not in row["approved_spaces"]:
            return None
        cfg = row["config_json"]
        secret = await self.store.first(credentials, registration_id=row["id"])
        binding = self.binding(row)
        token = None
        if (
            secret
            and secret["revoked_at"] is None
            and secret["credential_ref"] == binding.reference
            and secret["destination_bound"] == binding.destination
            and self.store.policy.external_extraction
            and set(cfg["source_refs"]).issubset(
                str(ref) for ref in self.store.policy.source_refs
            )
        ):
            try:
                token = decrypt(binding, secret["encrypted_value"])
            except CredentialUnavailable:
                pass  # Redacted unhealthy state; deterministic adapters remain available.
        adapter_type = LLMExtractor if cfg["kind"] == "llm" else WebhookExtractor
        return adapter_type(
            info(row),
            region=cfg["region"],
            retention_days=cfg["retention_days"],
            token=token,
            destination=binding.destination,
            timeout_seconds=cfg["timeout_seconds"],
            registration_id=row["id"],
            model=cfg.get("model"),
            source_refs=tuple(cfg["source_refs"]),
        )

    async def list_available(self, tenant_id: str) -> list[ExtractorInfo]:
        self.authorize(tenant_id)
        tx = self.store
        if tx.session is None:
            rows = tx.memory_rows(registrations, {"enabled": True})
        else:
            query = select(registrations).filter_by(**tx.scope, enabled=True)
            rows = [dict(r) for r in (await tx.session.execute(query)).mappings()]
        plugins = sorted(
            (info(r) for r in rows if str(tx.space.id) in r["approved_spaces"]),
            key=lambda i: i.name,
        )
        return [a.info for a in self._built_in.values()] + plugins

    async def register(self, tenant_id: str, config: Registration) -> ExtractorInfo:
        self.authorize(tenant_id)
        tx = self.store
        access(tx.request, tenant_id)
        if config.name in {*self._built_in, "deterministic-v1", "provider-v1"}:
            raise HTTPException(409, "Reserved extractor name")
        if not tx.policy.external_extraction or not set(config.source_refs).issubset(
            tx.policy.source_refs
        ):
            raise HTTPException(403, "External extraction consent required")
        if config.kind == "llm" and (not config.model or "structured" in config.formats):
            raise HTTPException(422, "LLM registration requires a model and transcript or text formats")
        old = await tx.first(registrations, name=config.name)
        if config.expected_revision != (old["revision"] if old else 0):
            raise HTTPException(409, "Registration revision changed")
        if tx.session is None and any(
            kind == registrations.name
            and r["tenant_id"] == tenant_id
            and r["name"] == config.name
            and r["space_id"] != str(tx.space.id)
            for (kind, _), r in tx.request.app.state.expertise_records.items()
        ):
            raise HTTPException(409, "Extractor name unavailable")
        now = server_now()
        row = dict(
            id=old["id"] if old else str(uuid4()),
            name=config.name,
            approved_spaces=[str(tx.space.id)],
            revision=config.expected_revision + 1,
            config_json=config.model_dump(mode="json", exclude={"expected_revision"}),
            enabled=True,
            created_at=old["created_at"] if old else now,
            updated_at=now,
        )
        if old and self.binding(old) != self.binding(row):
            secret = await tx.first(credentials, registration_id=old["id"])
            if secret:
                await tx.put(
                    credentials,
                    {**secret, "encrypted_value": None, "revoked_at": now},
                    existing=True,
                )
        try:
            await tx.put(registrations, row, existing=old is not None)
        except IntegrityError:
            raise HTTPException(409, "Extractor name unavailable") from None
        return info(row)

    async def provision(self, name: str, body: Provision) -> ExtractorInfo:
        tx = self.store
        access(tx.request, tx.tenant)
        row = await self.registration(name)
        binding = self.binding(row)
        if (
            binding.reference != str(body.credential_ref)
            or body.expected_revision != row["revision"]
        ):
            raise HTTPException(409, "Credential binding changed")
        token = body.value.get_secret_value()
        if not token.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in token):
            raise HTTPException(422, "Invalid credential")
        try:
            wrapped = encrypt(binding, token)
        except CredentialUnavailable:
            raise HTTPException(503, "Extractor credential unavailable") from None
        old = await tx.first(credentials, registration_id=row["id"])
        now = server_now()
        await tx.put(
            credentials,
            dict(
                id=old["id"] if old else str(uuid4()),
                registration_id=row["id"],
                credential_ref=binding.reference,
                destination_bound=binding.destination,
                encrypted_value=wrapped,
                rotation_at=now,
                revoked_at=None,
            ),
            existing=old is not None,
        )
        row.update(revision=row["revision"] + 1, updated_at=now)
        await tx.put(registrations, row, existing=True)
        return info(row)

    async def deregister(self, name: str) -> None:
        tx = self.store
        access(tx.request, tx.tenant)
        row = await self.registration(name)
        if tx.session is not None:
            await tx.session.execute(
                delete(credentials).filter_by(**tx.scope, registration_id=row["id"])
            )
            await tx.session.execute(
                delete(registrations).filter_by(**tx.scope, id=row["id"])
            )
        else:
            for cred in tx.memory_rows(credentials, {"registration_id": row["id"]}):
                del tx.request.app.state.expertise_records[credentials.name, cred["id"]]
            del tx.request.app.state.expertise_records[registrations.name, row["id"]]


async def check_external_capacity(
    tx: Intake, adapter: Plugin, units: int,
) -> tuple[date, str, dict[str, Any] | None]:
    """Check outstanding call capacity, including the separate LLM confidence call."""
    now = server_now()
    day = now.date()
    bucket = "ext:" + UUID(adapter.registration_id).hex
    settings = tx.request.app.state.settings
    total_bucket = "external-total"
    if tx.session is None:
        total = sum(
            row["used"] for (table, _), row in tx.request.app.state.expertise_records.items()
            if table == expertise_capacity.name and row["tenant_id"] == tx.tenant
            and row["day"] == day and row["bucket"] == total_bucket
        )
    else:
        total = await tx.session.scalar(
            select(func.sum(expertise_capacity.c.used)).filter_by(tenant_id=tx.tenant, day=day)
            .where(expertise_capacity.c.bucket == total_bucket)
        ) or 0
    row = await tx.first(expertise_capacity, day=day, bucket=bucket)
    used = row["used"] if row else 0
    if (total + units > settings.jm_extractor_tenant_daily_calls
            or used + units > settings.jm_extractor_registration_daily_calls):
        raise RateLimited("Daily external extractor capacity reached",
                          86400 - (now.hour * 3600 + now.minute * 60 + now.second))
    return day, bucket, row


async def reserve_external_call(tx: Intake, adapter: Plugin, scan: dict[str, Any] | None = None) -> None:
    """Charge one actual external attempt atomically, including an uncached readiness probe."""
    day, bucket, row = await check_external_capacity(tx, adapter, 1)
    total_bucket = "external-total"
    aggregate = await tx.first(expertise_capacity, day=day, bucket=total_bucket)
    for counter, name in ((row, bucket), (aggregate, total_bucket)):
        await tx.put(
            expertise_capacity,
            dict(id=counter["id"] if counter else str(uuid4()), day=day,
                 bucket=name, used=counter["used"] + 1 if counter else 1),
            existing=counter is not None,
        )
    if scan and (binding := scan.get("replay_binding")) and not binding.get("dispatched"):
        await tx.put(expertise_scans, {**scan, "replay_binding": {**binding, "dispatched": True}}, existing=True)


async def cached_health(
    cache: OrderedDict[tuple[str, int], tuple[float, ExtractorHealth]],
    adapter: ExtractorProtocol,
) -> ExtractorHealth:
    if not isinstance(adapter, Plugin) or adapter.token is None:
        return await adapter.health()
    key = adapter.registration_id, adapter.info.revision
    cached = cache.get(key)
    if cached and cached[0] > monotonic():
        cache.move_to_end(key)
        return cached[1]
    result = await adapter.health()
    cache[key] = monotonic() + 15, result
    if len(cache) > 256:
        cache.popitem(last=False)
    return result
