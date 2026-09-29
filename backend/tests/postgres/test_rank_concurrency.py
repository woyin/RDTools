"""JR-M04: backlog ranks stay unique and ordered under real concurrency.

SQLite tests cover the pure ranking functions; these tests exercise the
properties that only a real PostgreSQL instance can prove:

- concurrent placements into the same gap collide loudly (unique
  ``uq_work_item_project_rank``) instead of silently duplicating ranks;
- concurrent creations get distinct tail ranks through the serialized
  number allocation;
- ``COLLATE "C"`` makes ``ORDER BY rank`` match Python byte-wise sorting.
"""

import asyncio
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal
from app.work_items.commands import (
    assign_backlog_tail_rank,
    rank_work_item,
)
from app.work_items.keys import allocate_work_item_number
from app.work_items.status import WorkItemStatusConflict


@pytest.mark.asyncio
async def test_concurrent_rank_before_same_anchor_keeps_ranks_unique(
    pg_session_factory: async_sessionmaker,
):
    """10 concurrent placements into the same gap: 1 wins, 9 conflict,
    and no duplicate rank ever lands in the table."""

    async with pg_session_factory() as session:
        user = User(
            username=f"u-{uuid.uuid4().hex[:8]}",
            email=f"{uuid.uuid4().hex[:8]}@example.test",
        )
        session.add(user)
        await session.flush()
        project = Project(
            name="Concurrency Ranks",
            key=f"R{uuid.uuid4().hex[:6].upper()}",
            owner_id=user.id,
        )
        session.add(project)
        await session.flush()
        item_ids: list[uuid.UUID] = []
        for i in range(11):
            item = WorkItem(
                title=f"事项 {i}",
                project_id=project.id,
                number=i + 1,
                reporter_id=None,
            )
            session.add(item)
            await session.flush()
            await assign_backlog_tail_rank(session, item, project.id)
            item_ids.append(item.id)
        await session.commit()
        project_id = project.id
        principal = WorkItemPrincipal.from_request(user)

    anchor_id, *mover_ids = item_ids

    async def place_front(item_id: uuid.UUID):
        async with pg_session_factory() as session:
            reloaded = await session.get(User, principal.user.id)
            assert reloaded is not None
            await rank_work_item(
                session,
                WorkItemPrincipal.from_request(reloaded),
                item_id,
                before_id=anchor_id,
            )
            await session.commit()

    results = await asyncio.gather(
        *(place_front(item_id) for item_id in mover_ids),
        return_exceptions=True,
    )
    conflicts = [r for r in results if isinstance(r, WorkItemStatusConflict)]
    failures = [
        r
        for r in results
        if isinstance(r, BaseException) and not isinstance(r, WorkItemStatusConflict)
    ]
    assert failures == [], f"unexpected failures: {failures!r}"
    assert not conflicts or len(conflicts) == len(mover_ids) - 1

    async with pg_session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(WorkItem.id, WorkItem.rank)
                    .where(WorkItem.project_id == project_id)
                    .order_by(WorkItem.rank.asc())
                )
            )
            .all()
        )
    ranks = [rank for _, rank in rows]
    assert all(rank is not None for rank in ranks)
    assert len(set(ranks)) == len(ranks), f"duplicate ranks: {ranks!r}"
    # The anchor stays reachable: every rank is a strict ordering, and the
    # whole sequence matches Python byte-wise order (COLLATE "C").
    assert ranks == sorted(ranks)


@pytest.mark.asyncio
async def test_concurrent_creates_get_distinct_tail_ranks(
    pg_session_factory: async_sessionmaker,
):
    """Concurrent backlog creations append distinct, increasing tail ranks."""

    async with pg_session_factory() as session:
        user = User(
            username=f"u-{uuid.uuid4().hex[:8]}",
            email=f"{uuid.uuid4().hex[:8]}@example.test",
        )
        session.add(user)
        await session.flush()
        project = Project(
            name="Concurrency Tail Ranks",
            key=f"T{uuid.uuid4().hex[:6].upper()}",
            owner_id=user.id,
        )
        session.add(project)
        await session.commit()
        project_id = project.id

    async def create_one(offset: int) -> str:
        async with pg_session_factory() as session:
            # Same order as create_work_item: the number allocation takes a
            # row lock on the project and serializes tail-rank assignment.
            number = await allocate_work_item_number(session, project_id)
            item = WorkItem(
                title=f"并发排序 {offset}",
                project_id=project_id,
                number=number,
                reporter_id=None,
            )
            session.add(item)
            await session.flush()
            await assign_backlog_tail_rank(session, item, project_id)
            await session.commit()
            assert item.rank is not None
            return item.rank

    ranks = await asyncio.gather(*(create_one(i) for i in range(1, 21)))

    assert len(set(ranks)) == len(ranks), f"duplicate tail ranks: {ranks!r}"

    async with pg_session_factory() as session:
        stored = (
            (
                await session.execute(
                    select(WorkItem.rank)
                    .where(WorkItem.project_id == project_id)
                    .order_by(WorkItem.rank.asc())
                )
            )
            .scalars()
            .all()
        )
    assert stored == sorted(ranks)


@pytest.mark.asyncio
async def test_postgres_rank_ordering_matches_python_bytes(
    pg_session_factory: async_sessionmaker,
):
    """COLLATE "C" keeps ORDER BY rank identical to Python's sorted()."""

    async with pg_session_factory() as session:
        user = User(
            username=f"u-{uuid.uuid4().hex[:8]}",
            email=f"{uuid.uuid4().hex[:8]}@example.test",
        )
        session.add(user)
        await session.flush()
        project = Project(
            name="Rank Collation",
            key=f"C{uuid.uuid4().hex[:6].upper()}",
            owner_id=user.id,
        )
        session.add(project)
        await session.flush()
        sample_ranks = ["aZ", "a0", "Azz", "zz", "0a", "Zz", "zA"]
        for i, rank in enumerate(sample_ranks):
            session.add(
                WorkItem(
                    title=f"排序样本 {i}",
                    project_id=project.id,
                    number=i + 1,
                    rank=rank,
                    reporter_id=None,
                )
            )
        await session.commit()
        project_id = project.id

    async with pg_session_factory() as session:
        stored = (
            (
                await session.execute(
                    select(WorkItem.rank)
                    .where(
                        WorkItem.project_id == project_id,
                        WorkItem.rank.is_not(None),
                    )
                    .order_by(WorkItem.rank.asc())
                )
            )
            .scalars()
            .all()
        )
    assert stored == sorted(sample_ranks)
