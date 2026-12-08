"""Bounded retention work for signup proofs and idempotent import results."""
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.models import Domain, ProjectRequest, SignupChallenge

PAGE = 128


async def purge_challenges(session: AsyncSession, now: datetime) -> None:
    for condition in (SignupChallenge.consumed_at.is_not(None), SignupChallenge.expires_at <= now):
        ids = select(SignupChallenge.token_digest).where(condition).limit(PAGE)
        await session.execute(delete(SignupChallenge).where(SignupChallenge.token_digest.in_(ids))
                              .execution_options(synchronize_session=False))


async def purge_receipts(session: AsyncSession, project: UUID, now: datetime) -> None:
    """The caller holds the project write lock."""
    cols = (ProjectRequest.actor_key_id, ProjectRequest.operation, ProjectRequest.request_key)
    scope = (ProjectRequest.project_id == project, ProjectRequest.expires_at <= now)
    keys = select(*cols).where(*scope).order_by(ProjectRequest.expires_at).limit(PAGE)
    await session.execute(delete(ProjectRequest).where(*scope, tuple_(*cols).in_(keys))
                          .execution_options(synchronize_session=False))


async def maintenance(sessions: async_sessionmaker[AsyncSession]) -> None:
    now = datetime.now(timezone.utc)
    async with sessions.begin() as session:
        await purge_challenges(session, now)
    # Bound the work per tick. Each project lock is released before the next.
    for _ in range(16):
        async with sessions.begin() as session:
            if session.get_bind().dialect.name == "sqlite":
                await session.execute(text("BEGIN IMMEDIATE"))
            pid = await session.scalar(select(ProjectRequest.project_id).where(
                ProjectRequest.expires_at <= now).order_by(ProjectRequest.expires_at).limit(1))
            if pid is None:
                return
            if await session.scalar(select(Domain.id).where(Domain.id == pid).with_for_update()):
                await purge_receipts(session, pid, now)
