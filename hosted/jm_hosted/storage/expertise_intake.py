"""Scoped transactions for shadow intake. No ordinary decision or ledger writes."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, timezone
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Table, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted import expertise as ex
from jm_hosted._typing import Request
from jm_hosted.db.models import api_keys, expertise_scans as scans, spaces, tenants
from jm_hosted.scoring.expertise_extraction import Bundle, ScanInput
from jm_hosted.timing import server_now
from jm_hosted.middleware.errors import RateLimited
from jm_hosted.entities.relationships import lock_graph, memory_edges, endpoints
from jm_hosted.models import Space
from jm_hosted.routers.expertise_policy import access
from jm_hosted.routers.transfer import lookup
from jm_hosted.scoring.epochs import active_epoch
from jm_hosted.storage.entity_erasure import barrier
from jm_hosted.storage.entity_snapshot import (
    build_snapshot,
    linked_specs,
    load_db_snapshot,
)


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


@dataclass
class Intake:
    request: Request
    tenant: str
    space: Space
    policy: ex.Policy
    session: AsyncSession | None
    pending: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)

    scan_period: date | None = None

    @property
    def scope(self) -> dict[str, str]:
        return {"tenant_id": self.tenant, "space_id": str(self.space.id)}

    def memory_rows(
        self, table: Table, filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        criteria = {**self.scope, **filters}
        rows = self.request.app.state.expertise_records | self.pending
        return [
            r
            for (kind, _), r in rows.items()
            if kind == table.name and all(r[k] == v for k, v in criteria.items())
        ]

    async def first(self, table: Table, **filters: Any) -> dict[str, Any] | None:
        if self.session is None:
            return next(iter(self.memory_rows(table, filters)), None)
        result = await self.session.execute(
            select(table).filter_by(**self.scope, **filters).limit(1)
        )
        row = result.mappings().first()
        return dict(row) if row is not None else None

    def scan_context(self, bundle: Bundle | None) -> str:
        return digest([self.policy.revision, self.space.revision, self.space.config.model_dump(mode="json"),
                       bundle.calibration_record() if bundle else None])

    def plugin_binding(self, source: ScanInput, bundle: Bundle | None) -> dict[str, Any]:
        return {
            "version": digest([source.source_ref, source.source_version]),
            "content": digest([source.input.model_dump(mode="json"), source.source_kind]),
            "context": self.scan_context(bundle),
            "aliases": [],
        }

    async def plugin_replay(self, fingerprint: str, binding: dict[str, Any], key: UUID) -> dict[str, Any] | None:
        """Resolve a live registration request under the space lock in either rollout mode."""
        now = server_now()
        if self.session is None:
            live = [row for row in self.memory_rows(scans, {})
                    if row["expires_at"].replace(tzinfo=timezone.utc) > now]
        else:
            # At most two UTC days of the existing 20-per-day scan allowance.
            query = select(scans.c.id, scans.c.status, scans.c.digest, scans.c.replay_binding, scans.c.expires_at).filter_by(
                **self.scope
            ).where(scans.c.expires_at > now)
            live = [dict(row) for row in (await self.session.execute(query)).mappings()]
        match = None
        for row in live:
            if row["status"] == "expired":
                continue
            prior = row.get("replay_binding")
            if not prior:
                # Compatibility with leased sources reserved before the migration.
                if row["digest"] == fingerprint:
                    match = row
                continue
            if str(key) in prior["aliases"]:
                if row["digest"] != fingerprint:
                    raise HTTPException(409, "Conflicting scan replay")
                return await self.first(scans, id=row["id"])
            if prior["version"] != binding["version"]:
                continue
            if prior["content"] != binding["content"]:
                raise HTTPException(409, "Source content changed; submit a new source version")
            if (row["digest"] == fingerprint and prior["context"] == binding["context"]
                    and (row["status"] != "failed" or prior.get("dispatched"))):
                match = row
        if match is None:
            return None
        match = await self.first(scans, id=match["id"])
        if match and (prior := match.get("replay_binding")):
            if len(prior["aliases"]) >= 100:
                raise RateLimited("Scan replay key capacity reached", max(1, int(
                    (match["expires_at"].replace(tzinfo=timezone.utc) - now).total_seconds()) + 1))
            match["replay_binding"] = {**prior, "aliases": [*prior["aliases"], str(key)]}
            await self.put(scans, match, existing=True)
        return match

    async def count(self, table: Table, **filters: Any) -> int:
        if self.session is None:
            return len(self.memory_rows(table, filters))
        query = (
            select(func.count()).select_from(table).filter_by(**self.scope, **filters)
        )
        return int(await self.session.scalar(query) or 0)

    async def reserve_monthly_scan(self) -> None:
        """Charge a new preview in the same transaction as its scoped reservation."""
        from jm_hosted.billing.feature_gate import access_plan, billing_scope, gate
        from jm_hosted.billing.metering import initialize_month
        from jm_hosted.db.models import monthly_usage
        from jm_hosted.billing.tiers import next_month, tier
        now = server_now()
        period = now.date().replace(day=1)
        scope = billing_scope(self.request, self.tenant)
        plan = access_plan(self.request)
        if self.session is not None:
            current = await initialize_month(self.session, self.tenant, now)
            if scope is not None:
                plan = current
        gate.require(plan, "scavenging")
        cap = tier(plan, scope).scans_limit
        if self.session is None:
            used = self.request.app.state.monthly_scans.get((self.tenant, period), 0)
            allowed = cap is None or used < cap
        else:
            charge = update(monthly_usage).filter_by(tenant_id=self.tenant, month=period)
            if cap is not None:
                charge = charge.where(monthly_usage.c.scans < cap)
            allowed = await self.session.scalar(charge.values(scans=monthly_usage.c.scans + 1)
                                                .returning(monthly_usage.c.scans)) is not None
        if not allowed:
            reset = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            reset += next_month(period) - period
            raise RateLimited("Monthly expertise scan limit reached", max(1, int((reset - now).total_seconds())))
        self.scan_period = period

    async def put(
        self, table: Table, row: dict[str, Any], *, existing: bool = False
    ) -> None:
        if table is scans and not existing:
            await self.reserve_monthly_scan()
        row = {**row, **self.scope}
        if self.session is None:
            self.pending[table.name, row["id"]] = row
            return
        stmt = (
            update(table).filter_by(id=row["id"], **self.scope)
            if existing
            else insert(table)
        )
        await self.session.execute(stmt.values(**row))

    async def evidence(self, eid: UUID) -> ex.Eligibility | None:
        if self.session is None:
            rows = ex.memory_eligibility(
                self.request, self.tenant, self.space.id, self.policy, eid
            )
            return rows[0] if rows else None
        row = (
            await self.session.execute(
                ex.eligibility_query(self.tenant, self.space.id, eid)
            )
        ).first()
        return (
            ex.result(eid, row.n, bool(row.unknown), row.latched, self.policy)
            if row
            else None
        )

    async def snapshot_key(
        self, eid: UUID, category: str, values: dict[str, float]
    ) -> tuple[str, list[str]] | None:
        cfg = self.space.config
        args: dict[str, Any] = dict(
            tenant=self.tenant,
            space_id=self.space.id,
            entity_id=eid,
            category=category,
            config=cfg,
            provided_factors=values,
        )
        if self.session is None:
            state = self.request.app.state
            row = state.entities.get((self.tenant, eid))
            if row is None:
                return None
            mapping = state.entity_maps.get((self.tenant, self.space.id), {})
            peers = {}
            for name, spec in linked_specs(
                mapping.get("definition"), row["entity_type"], category
            ).items():
                _, end = endpoints(spec["direction"])
                edges = memory_edges(
                    state.entity_links.values(),
                    self.tenant,
                    str(eid),
                    spec["relationship"],
                    spec["direction"],
                    spec["limit"] + 1,
                )
                peers[name] = [
                    (edge, state.entities.get((self.tenant, UUID(str(edge[end])))))
                    for edge in edges
                ]
            snap = build_snapshot(
                **args,
                row=row,
                peers=peers,
                map_definition=mapping.get("definition"),
                map_revision=mapping.get("revision"),
            )
            epoch = state.entity_epochs.active(self.tenant, self.space.id)
            epoch_id = epoch.id if epoch else None
            reset = state.scorer_resets.get((self.tenant, self.space.id))
        else:
            snap = await load_db_snapshot(self.session, **args)
            active = await active_epoch(self.session, str(self.space.id))
            epoch_id = active["id"] if active else None
            reset = await self.session.scalar(
                select(spaces.c.scorer_reset_at).filter_by(
                    tenant_id=self.tenant, id=str(self.space.id)
                )
            )
        if tuple(values[f] for f in cfg.factors) != snap.factor_vector:
            return None
        return digest(
            [
                snap.entity_revision,
                snap.dependencies,
                snap.map_revision,
                epoch_id,
                reset,
                self.space.revision,
                cfg.model_dump(mode="json"),
                self.policy.revision,
            ]
        ), sorted({peer for _, peer, _ in snap.dependencies})


@asynccontextmanager
async def transaction(
    request: Request, tenant: str, sid: UUID, *, billing: bool = False, review: bool = False
) -> AsyncIterator[Intake]:
    access(request, tenant, read=review)
    state = request.app.state

    async def context(session: AsyncSession | None) -> Intake:
        if session is None:
            policy = ex.memory_policy(request, tenant, sid)
            if (tenant, sid) in getattr(state, "entity_erasure_barriers", {}):
                raise HTTPException(410, "Erasure in progress")
        else:
            await lock_graph(session, tenant, writing=False)
            if billing:
                # Also fence first-map and epoch-checkpoint FK inserts on PostgreSQL.
                await session.execute(
                    select(spaces.c.id)
                    .filter_by(tenant_id=tenant, id=str(sid))
                    .with_for_update()
                )
            policy = await ex.read_policy(session, tenant, sid, lock=True)
            owner = (
                select(tenants.c.id)
                .filter_by(id=tenant, zdr=False)
                .with_for_update(read=not billing)
            )
            key_id = ex.issuer(request, tenant)
            allowed = (
                select(api_keys.c.id)
                .filter_by(tenant_id=tenant, id=key_id, revoked_at=None)
                .where(api_keys.c.role.in_(("owner", "verifier") if review else ("owner",)))
                .with_for_update(read=True)
            )
            if not await session.scalar(owner) or not await session.scalar(allowed):
                raise HTTPException(403, "Active expertise authorization required")
            if (
                not state.store.journal
                or len(os.environ.get("ZDR_MASTER_KEY", "").encode()) < 32
            ):
                raise HTTPException(503, "Expertise persistence is unavailable")
            if await barrier(
                session, str(sid)
            ) or await state.store.deletion_journal().requested(tenant):
                raise HTTPException(410, "Erasure in progress")
        if not policy.enabled:
            raise HTTPException(404, "Expertise is not enabled")
        space = await lookup(session, request, tenant, sid)
        if space is None:
            raise HTTPException(404, "Space not found")
        return Intake(request, tenant, space, policy, session)

    if state.store is None:
        with state.write_lock:
            intake = await context(None)
            yield intake
            state.expertise_records.update(intake.pending)
            if intake.scan_period:
                key = (tenant, intake.scan_period)
                state.monthly_scans[key] = state.monthly_scans.get(key, 0) + 1
    else:
        async with state.store.space_write(tenant) as session:
            yield await context(session)
