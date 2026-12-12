"""Scoped, paged task-overlap queries shared by both agreement views."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Domain, LabelLog
from db.repository import active_verified_evidence


async def overlap_counts(session: AsyncSession, project: Domain, limit: int, offset: int, *,
                         verified: bool = False, selected: list[str] | None = None):
    task, who, cat = LabelLog.source_task_id, LabelLog.annotator_id, LabelLog.category
    scope = [LabelLog.domain_id == project.domain_id, LabelLog.tenant_id == project.tenant_id,
             task.is_not(None), who.is_not(None), cat.is_not(None)]
    if verified:
        scope.append(active_verified_evidence(project.domain_id, project.tenant_id))
    else:
        scope.append(LabelLog.superseded_by.is_(None))
    # First identify shared tasks without enumerating pairs among all raters.
    shared = select(task).where(*scope).group_by(task).having(func.min(who) != func.max(who))
    names_query = select(who).where(*scope, task.in_(shared)).distinct().order_by(who)
    if selected is not None:
        names_query = names_query.where(who.in_(selected))
    names = list(await session.scalars(names_query.offset(offset).limit(limit)))
    filters = [*scope, who.in_(names)]
    if verified:
        # Ambiguous multi-category ratings were excluded by the dashboard oracle.
        observations = select(task.label("task"), who.label("who"), func.min(cat).label("cat"),
                              func.min(cat).label("action")).where(*filters).group_by(task, who).having(
                                  func.min(cat) == func.max(cat)).cte("observations")
    else:
        latest = select(task.label("task"), who.label("who"), cat.label("cat"),
            func.coalesce(func.nullif(LabelLog.actual_action, ""), LabelLog.recommended_action, "").label("action"),
            func.row_number().over(partition_by=(task, who),
                order_by=(LabelLog.scored_at.desc(), LabelLog.id.desc())).label("n")).where(*filters).subquery()
        observations = select(latest.c.task, latest.c.who, latest.c.cat, latest.c.action).where(latest.c.n == 1).cte("observations")
    a, b = observations.alias("rating_a"), observations.alias("rating_b")
    matches = (a.c.cat == b.c.cat) & (a.c.action == b.c.action)
    counts = select(a.c.who.label("annotator_a"), b.c.who.label("annotator_b"),
                    a.c.cat.label("cat_a"), b.c.cat.label("cat_b"), func.count().label("n"),
                    func.count().filter(matches).label("hits")).select_from(a.join(b, (a.c.task == b.c.task) & (a.c.who < b.c.who))
                    ).group_by(a.c.who, b.c.who, a.c.cat, b.c.cat)
    return names, counts, select(observations.c.cat).distinct().order_by(observations.c.cat)
