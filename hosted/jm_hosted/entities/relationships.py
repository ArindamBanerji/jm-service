"""Directed relationship admission and bounded neighbor reads."""
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import HTTPException
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import entity_links

Direction = Literal["out", "in"]


async def lock_graph(session: AsyncSession, tenant: str, *, writing: bool = True) -> None:
    """Serialize topology changes against score snapshots and erasure within a tenant."""
    if session.get_bind().dialect.name == "postgresql":
        lock = func.pg_advisory_xact_lock if writing else func.pg_advisory_xact_lock_shared
        await session.execute(select(lock(func.hashtextextended("jm/relationships/" + tenant, 0))))


@dataclass(frozen=True)
class Relation:
    source: str
    target: str
    outgoing: int
    incoming: int
    hierarchical: bool = False


# An encounter is a project and its intake measurement set is a system record.
RELATIONS = {
    "intake": Relation("project", "system", 1, 1),
    "parent": Relation("project", "project", 1, 32, True),
    "member": Relation("project", "person", 32, 32),
}


def endpoints(direction: Direction) -> tuple[str, str]:
    if direction == "out":
        return "source_entity_id", "target_entity_id"
    return "target_entity_id", "source_entity_id"


async def db_edges(session: AsyncSession, tenant: str, node: str, kind: str,
                   direction: Direction, limit: int, after: str | None = None) -> list[Any]:
    start, _ = endpoints(direction)
    query = select(entity_links).where(entity_links.c.tenant_id == tenant,
        entity_links.c[start] == node, entity_links.c.link_type == kind)
    if after:
        query = query.where(entity_links.c.id > after)
    return list((await session.execute(query.order_by(entity_links.c.id).limit(limit))).mappings())


def memory_edges(rows: Iterable[dict[str, Any]], tenant: str, node: str, kind: str,
                 direction: Direction, limit: int, after: str | None = None) -> list[Any]:
    start, _ = endpoints(direction)
    matches = (r for r in rows if r["tenant_id"] == tenant and str(r[start]) == node
               and r["link_type"] == kind and (after is None or str(r["id"]) > after))
    from heapq import nsmallest
    return nsmallest(limit, matches, key=lambda r: str(r["id"]))


async def admit(source: Mapping[str, Any], target: Mapping[str, Any], kind: str,
                edges: Callable[[str, Direction, int], Awaitable[list[Any]]]) -> None:
    if str(source.get("space_id")) != str(target.get("space_id")):
        raise HTTPException(422, "Relationship endpoints must share a space")
    relation = RELATIONS.get(kind)
    if relation is None:
        if source.get("space_id") is None or kind in {"related_to", "peer"}:
            return
        raise HTTPException(422, "Undeclared relationship")
    if not source.get("space_id") or (source["entity_type"], target["entity_type"]) != (relation.source, relation.target):
        raise HTTPException(422, "Invalid endpoint types or scope")
    start, end = str(source["id"]), str(target["id"])
    bounds: tuple[tuple[str, Direction, int], ...] = ((start, "out", relation.outgoing), (end, "in", relation.incoming))
    for node, direction, cap in bounds:
        if len(await edges(node, direction, cap)) >= cap:
            raise HTTPException(409, "Relationship cardinality exceeded")
    if relation.hierarchical:
        frontier = {end}
        seen: set[str] = set()
        for depth in range(9):
            pending: set[str] = set()
            for node in sorted(frontier):
                if node == start:
                    raise HTTPException(409, "Hierarchy cycle")
                seen.add(node)
                remaining = 256 - len(seen)
                if remaining < 0:
                    raise HTTPException(422, "Hierarchy node limit")
                for edge in await edges(node, "out", remaining + 1):
                    pending.add(str(edge["target_entity_id"]))
            frontier = pending - seen
            if not frontier:
                break
            if depth == 8 or len(seen | frontier) > 256:
                raise HTTPException(422, "Hierarchy traversal limit")
