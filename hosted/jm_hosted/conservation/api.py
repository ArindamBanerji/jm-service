"""Authenticated tenant conservation control plane and consistent report pages."""

from __future__ import annotations
import hashlib
import hmac
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID
from jm_hosted.contracts import IdempotencyKey
from fastapi import APIRouter, Header, HTTPException, Query
from jm_hosted._typing import Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Float, and_, cast, func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from jm_hosted.db.models import api_keys, spaces
from jm_hosted.routers.admin import _store
from jm_hosted.safety.audit import append
from jm_hosted.safety.entity_keys import read_cursor, sign_cursor
from . import budget
from .schema import changes, days, grants, members, policy, space_days

router = APIRouter()


class PolicyIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    enabled: bool
    theta_min_aggregate: float = Field(ge=0)
    max_automation_rate: Decimal = Field(ge=0, le=1, decimal_places=6)
    gate_closure_policy: Literal["LIFO", "LOWEST_ACCURACY"]


async def permission(
    s: AsyncSession, request: Request, tenant: str, *, admin: bool
) -> str:
    if getattr(request.state, "tenant_id", None) != tenant:
        raise HTTPException(404, "Tenant unavailable")
    actor = str(getattr(request.state, "key_id", ""))
    grant = (
        await s.execute(
            select(grants.c.can_admin)
            .join(api_keys, api_keys.c.id == grants.c.key_id)
            .where(
                grants.c.tenant_id == tenant,
                grants.c.key_id == actor,
                api_keys.c.tenant_id == tenant,
                api_keys.c.revoked_at.is_(None),
                api_keys.c.role == "owner",
            )
        )
    ).first()
    if grant is None or (admin and not grant.can_admin):
        raise HTTPException(403, "Tenant conservation permission required")
    return actor


@router.put("/tenants/{tenant_id}/conservation-permissions/{key_id}")
async def grant_owner(
    tenant_id: UUID, key_id: UUID, request: Request, admin: bool = True
) -> dict[str, Any]:
    # Both credentials are required. Middleware authenticates the tenant owner.
    expected = request.app.state.settings.operator_token
    given = request.headers.get("X-JM-Operator-Token", "")
    if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(403, "Operator credential required")
    tenant = str(tenant_id)
    if (
        getattr(request.state, "tenant_id", None) != tenant
        or getattr(request.state, "key_role", None) != "owner"
    ):
        raise HTTPException(403, "Tenant owner required")
    async with _store(request).space_write(tenant) as s:
        await budget.locked(s, tenant)
        caller = getattr(request.state, "key_id", None)
        if not await s.scalar(
            select(api_keys.c.id)
            .filter_by(id=caller, tenant_id=tenant, role="owner", revoked_at=None)
            .with_for_update()
        ):
            raise HTTPException(403, "Active owner key required")
        if not await s.scalar(
            select(api_keys.c.id).where(
                api_keys.c.id == str(key_id),
                api_keys.c.tenant_id == tenant,
                api_keys.c.role == "owner",
                api_keys.c.revoked_at.is_(None),
            )
        ):
            raise HTTPException(404, "Active owner key unavailable")
        await budget.save(
            s, grants, dict(tenant_id=tenant, key_id=str(key_id)), dict(can_admin=admin)
        )
        await append(
            s, tenant, "CONSERVATION_GRANT", object_id=str(key_id), tenant_locked=True
        )
    return dict(key_id=key_id, can_admin=admin)


@router.put("/tenants/{tenant_id}/conservation")
async def configure(
    tenant_id: UUID,
    body: PolicyIn,
    request: Request,
    request_key: IdempotencyKey,
    revision: int = Header(alias="If-Revision", ge=0),
) -> dict[str, Any]:
    tenant = str(tenant_id)
    if getattr(request.state, "tenant_id", None) != tenant:
        raise HTTPException(404, "Tenant unavailable")
    fingerprint = hashlib.sha256(
        json.dumps([body.model_dump(mode="json"), revision], sort_keys=True).encode()
    ).hexdigest()
    async with _store(request).space_write(tenant) as s:
        p = await budget.locked(s, tenant)
        actor = await permission(s, request, tenant, admin=True)
        replay = (
            (
                await s.execute(
                    select(changes).filter_by(
                        tenant_id=tenant, request_key=str(request_key)
                    )
                )
            )
            .mappings()
            .first()
        )
        if replay:
            if replay["request_hash"] != fingerprint or replay["actor"] != actor:
                raise HTTPException(409, "Conflicting policy replay")
            return dict(replay["result"])
        if revision != p["revision"]:
            raise HTTPException(409, "Policy revision changed")
        now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        await s.execute(
            update(policy)
            .filter_by(tenant_id=tenant)
            .values(
                enabled=body.enabled,
                theta_min_aggregate=body.theta_min_aggregate,
                rate_ppm=budget.ppm(body.max_automation_rate),
                closure=body.gate_closure_policy,
                revision=revision + 1,
                seq=policy.c.seq + 1,
                updater=actor,
                updated_at=now,
            )
        )
        if body.enabled and not p["enabled"]:
            for ident in await s.scalars(
                select(spaces.c.id).where(spaces.c.tenant_id == tenant)
            ):
                await budget.refresh_space(s, tenant, ident)
        await budget.evaluate(s, tenant, now, force=True)
        result = dict(
            **body.model_dump(mode="json"),
            revision=revision + 1,
            updated_at=now.isoformat(),
        )
        await s.execute(
            insert(changes).values(
                tenant_id=tenant,
                request_key=str(request_key),
                actor=actor,
                revision=revision + 1,
                request_hash=fingerprint,
                result=result,
            )
        )
        await append(
            s,
            tenant,
            "CONSERVATION_POLICY",
            object_id=str(request_key),
            tenant_locked=True,
        )
        return result


async def summary(s: AsyncSession, p: Any, day: date) -> dict[str, Any]:
    count = (
        (await s.execute(select(days).filter_by(tenant_id=p["tenant_id"], utc_day=day)))
        .mappings()
        .first()
    )
    i, v, c = p["issued_window"], p["verified"], p["confirmed"]
    signal, enough = budget.pooled(i, v, c, p["theta_min_aggregate"])
    n, a = (count["issued"], count["act_authorized"]) if count else (0, 0)
    reasons = []
    if not p["enabled"]:
        reasons.append("disabled")
    if p["first_complete_day"] is not None and day < p["first_complete_day"]:
        reasons.append("incomplete_historical_day")
    if not enough:
        reasons.append("pooled_evidence")
    if not budget.fits(n, a, p["rate_ppm"]):
        reasons.append("daily_budget")
    return dict(
        as_of=datetime.now(timezone.utc).isoformat(),  # TIMING-SAFE: server-owned UTC timestamp
        day=day.isoformat(),
        enabled=p["enabled"],
        policy_revision=p["revision"],
        I=i,
        V=v,
        C=c,
        signal=signal,
        theta_min_aggregate=p["theta_min_aggregate"],
        max_automation_rate=p["rate_ppm"] / budget.SCALE,
        issued=n,
        act_authorized=a,
        automation_rate=a / n if n else None,
        over_ceiling=a * budget.SCALE > n * p["rate_ppm"],
        effective_at=p["updated_at"],
        status="CLOSED" if reasons else "OPEN",
        reason_codes=reasons,
    )


@asynccontextmanager
async def report_snapshot(
    request: Request, tenant: str
) -> AsyncIterator[tuple[AsyncSession, Any]]:
    async with _store(request).sessions() as s:
        if s.get_bind().dialect.name == "postgresql":
            await s.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        else:
            await s.execute(text("BEGIN"))
        await permission(s, request, tenant, admin=False)
        p = (
            (await s.execute(select(policy).where(policy.c.tenant_id == tenant)))
            .mappings()
            .one()
        )
        yield s, p


@router.get("/tenants/{tenant_id}/gate")
async def gate(tenant_id: UUID, request: Request) -> dict[str, Any]:
    tenant = str(tenant_id)
    async with report_snapshot(request, tenant) as (s, p):
        return await summary(s, p, datetime.now(timezone.utc).date())  # TIMING-SAFE: server-owned UTC timestamp


@router.get("/tenants/{tenant_id}/automation-report")
async def report(
    tenant_id: UUID,
    request: Request,
    day: date | None = None,
    cursor: str | None = None,
    limit: int = Query(50, ge=1, le=100),
) -> dict[str, Any]:
    tenant = str(tenant_id)
    day = day or datetime.now(timezone.utc).date()  # TIMING-SAFE: server-owned UTC timestamp
    scope = "conservation/" + day.isoformat()
    async with report_snapshot(request, tenant) as (s, p):
        d = space_days.c
        ratio = func.coalesce(
            cast(d.act_authorized, Float) / func.nullif(d.issued, 0), -1.0
        )
        q = (
            select(
                spaces.c.id,
                spaces.c.deleted_at,
                d.issued,
                d.act_authorized,
                ratio.label("rate"),
            )
            .select_from(
                spaces.outerjoin(
                    space_days,
                    and_(
                        d.tenant_id == tenant,
                        d.space_id == spaces.c.id,
                        d.utc_day == day,
                    ),
                )
            )
            .where(spaces.c.tenant_id == tenant)
        )
        if cursor:
            try:
                mark = read_cursor(cursor, tenant=tenant, scope=scope)
                if (mark["revision"], mark["seq"]) != (p["revision"], p["seq"]):
                    raise HTTPException(409, "Report changed; restart pagination")
                q = q.where(
                    (ratio < mark["rate"])
                    | ((ratio == mark["rate"]) & (spaces.c.id > mark["id"]))
                )
            except (ValueError, KeyError):
                raise HTTPException(422, "Invalid report cursor") from None
        rows = list(
            await s.execute(q.order_by(ratio.desc(), spaces.c.id).limit(limit + 1))
        )
        visible = rows[:limit]
        token = None
        if len(rows) > limit:
            end = visible[-1]
            token = sign_cursor(
                dict(
                    tenant=tenant,
                    scope=scope,
                    seq=p["seq"],
                    revision=p["revision"],
                    rate=end.rate,
                    id=end.id,
                )
            )
        total = await summary(s, p, day)
        return dict(
            as_of=total["as_of"],
            policy_revision=p["revision"],
            tenant_totals=total,
            items=[
                dict(
                    space_id=r.id,
                    active=r.deleted_at is None,
                    issued=r.issued or 0,
                    act_authorized=r.act_authorized or 0,
                    automation_rate=r.rate if r.rate >= 0 else None,
                    near_ceiling=r.rate >= 0.9 * p["rate_ppm"] / budget.SCALE
                    if p["rate_ppm"]
                    else bool(r.act_authorized),
                )
                for r in visible
            ],
            next_cursor=token,
        )
