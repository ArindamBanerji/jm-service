"""Per-category modality diagnostics and explicit GLVQ overrides."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import and_, select, update

from jm_hosted._typing import Request
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.billing.feature_gate import access_plan, gate
from jm_hosted.db.models import decisions, observations, spaces
from jm_hosted.models import ScorerType, SpaceCreate, Wire
from jm_hosted.mode_detection import detect_modes, should_switch
from jm_hosted.routers.transfer import lookup, snapshot
from jm_hosted.storage.entity_snapshot import receipt_factors

router = APIRouter(tags=["Scorer diagnostics"])


class CategoryScorerIn(Wire):
    scorer: ScorerType
    prototypes: int | None = Field(default=None, ge=2, le=8)


def _accuracy(decisions_for_category: list[dict]) -> float:
    labeled = [d for d in decisions_for_category if d.get("verdict") in {"CONFIRM", "OVERRIDE"}]
    if not labeled:
        return 0.0
    return sum(d["verdict"] == "CONFIRM" for d in labeled) / len(labeled)


async def _category_data(request: Request, tenant: str, space_id: UUID) -> tuple[SpaceCreate, list[dict]]:
    async with snapshot(request) as session:
        space = await lookup(session, request, tenant, space_id)
        if space is None:
            raise HTTPException(404, "Space not found")
        config = space.config
        rows: list[dict] = []
        if session is None:
            state = request.app.state
            for decision in state.decisions.values():
                if decision.tenant == tenant and decision.space_id == space_id:
                    observation = state.finals.get(decision.receipt_id)
                    rows.append({"category": decision.category, "factors": None if decision.tenant_zdr else list(decision.factors),
                                 "verdict": observation})
        else:
            d, o = decisions.c, observations.c
            query = select(d.category, d.receipt_id, d.factors, o.verdict).select_from(
                decisions.outerjoin(observations, and_(o.receipt_id == d.receipt_id, o.verdict != "NO_LABEL"))
            ).where(d.tenant_id == tenant, d.space_id == str(space_id))
            result = await session.execute(query)
            for category, receipt_id, stored, verdict in result:
                rows.append({"category": category, "factors": receipt_factors(stored, tenant, str(receipt_id)),
                             "verdict": verdict})
        return config, rows


@router.get("/spaces/{space_id}/categories/modality")
async def modality(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> dict:
    config, rows = await _category_data(request, tenant, space_id)
    result = []
    for category in config.categories:
        category_rows = [row for row in rows if row["category"] == category]
        accuracy = _accuracy(category_rows)
        mode_count = detect_modes(category_rows, category)
        scorer = config.category_scorers.get(category, config.scorer_type)
        result.append({"category": category, "accuracy": accuracy, "mode_count": mode_count,
                       "scorer": scorer, "recommendation": "switch_to_glvq"
                       if any(row["verdict"] in {"CONFIRM", "OVERRIDE"} for row in category_rows)
                       and should_switch(accuracy, mode_count) and scorer == "profile" else "keep"})
    return {"categories": result}


@router.post("/spaces/{space_id}/categories/{category}/scorer")
async def switch_category(space_id: UUID, category: str, payload: CategoryScorerIn,
                          request: Request, tenant: str = Depends(tenant_id)) -> dict:
    require_role(request, {"owner"})
    if payload.scorer == "glvq":
        gate.require(access_plan(request), "glvq")
    config, rows = await _category_data(request, tenant, space_id)
    if category not in config.categories:
        raise HTTPException(404, "Category not found")
    category_rows = [row for row in rows if row["category"] == category and row["factors"]]
    modes = detect_modes(category_rows, category)
    if payload.scorer == "glvq" and len(category_rows) < 2:
        raise HTTPException(422, "GLVQ requires at least two category decisions")
    prototypes = payload.prototypes or min(8, max(2, 2 * modes))
    if payload.scorer == "glvq" and prototypes > len(category_rows):
        raise HTTPException(422, "Prototype count cannot exceed category decisions")
    def changed(current: SpaceCreate) -> SpaceCreate:
        values = dict(current.category_scorers)
        counts = dict(current.category_prototypes)
        if payload.scorer == "glvq":
            values[category] = "glvq"
            counts[category] = prototypes
        else:
            values.pop(category, None)
            counts.pop(category, None)
        return current.model_copy(update={"category_scorers": values, "category_prototypes": counts})
    if request.app.state.store is None:
        with request.app.state.write_lock:
            space = request.app.state.spaces.get((tenant, space_id))
            if space is None:
                raise HTTPException(404, "Space not found")
            space.config = changed(space.config)
            return {"category": category, "scorer": payload.scorer, "prototypes": prototypes,
                    "revision": space.revision}
    async with request.app.state.store.space_write(tenant, exclusive=True) as session:
        row = (await session.execute(select(spaces).where(spaces.c.tenant_id == tenant,
            spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)).with_for_update())).mappings().first()
        if row is None:
            raise HTTPException(404, "Space not found")
        # The revision belongs to the authenticated tensor checkpoint.
        revision = int(row["revision"])
        updated = changed(SpaceCreate.model_validate(row["config"]))
        await session.execute(update(spaces).where(spaces.c.tenant_id == tenant, spaces.c.id == str(space_id)).values(
            config=updated.model_dump(mode="json", exclude={"effective_from", "effective_until"}), revision=revision))
        return {"category": category, "scorer": payload.scorer, "prototypes": prototypes, "revision": revision}
