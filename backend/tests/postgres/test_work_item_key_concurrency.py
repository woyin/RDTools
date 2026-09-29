"""JR-M01: concurrent creation cannot duplicate or skip project numbers.

50 concurrent creators allocate numbers through the same
``UPDATE projects ... RETURNING`` counter; the inserted rows must cover
1..50 exactly once, with no gaps and no duplicates.
"""

import asyncio
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.keys import allocate_work_item_number


@pytest.mark.asyncio
async def test_concurrent_creators_allocate_distinct_gapless_numbers(
    pg_engine, pg_session_factory: async_sessionmaker
):
    async with pg_session_factory() as session:
        user = User(username=f"u-{uuid.uuid4().hex[:8]}", email=f"{uuid.uuid4().hex[:8]}@example.test")
        session.add(user)
        await session.flush()
        project = Project(
            name="Concurrency Keys",
            key=f"K{uuid.uuid4().hex[:6].upper()}",
            owner_id=user.id,
        )
        session.add(project)
        await session.commit()
        project_id = project.id

    async def create_one(offset: int) -> int:
        async with pg_session_factory() as session:
            number = await allocate_work_item_number(session, project_id)
            session.add(
                WorkItem(
                    title=f"并发 {offset}",
                    project_id=project_id,
                    number=number,
                    reporter_id=None,
                )
            )
            await session.commit()
            return number

    numbers = await asyncio.gather(*(create_one(i) for i in range(50)))

    assert sorted(numbers) == list(range(1, 51))

    async with pg_session_factory() as session:
        stored = (
            (
                await session.execute(
                    select(WorkItem.number).where(WorkItem.project_id == project_id)
                )
            )
            .scalars()
            .all()
        )
    assert sorted(stored) == list(range(1, 51))
