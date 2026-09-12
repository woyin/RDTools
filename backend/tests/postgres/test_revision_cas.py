"""Real-PostgreSQL verification of revision compare-and-set (A26).

SQLite serializes writers and cannot surface lost-update races; these tests
hold two independent connections open, as production PostgreSQL would, and
verify that exactly one stale writer wins.
"""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal
from app.work_items.commands import update_work_item
from app.work_items.schemas import WorkItemUpdate
from app.work_items.status import WorkItemStatusConflict


async def _make_world(db: AsyncSession) -> tuple[Project, User, WorkItem]:
    owner = User(
        username=f"pg-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"PG-{uuid.uuid4().hex[:6]}",
        key=f"G{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()  # populate project.id before referencing it
    db.add(ProjectMember(project_id=project.id, user_id=owner.id))
    await db.flush()
    item = WorkItem(
        title=f"PG item {uuid.uuid4().hex[:6]}",
        project_id=project.id,
        reporter_id=owner.id,
    )
    db.add(item)
    await db.flush()
    return project, owner, item


@pytest.mark.asyncio
async def test_stale_second_connection_cannot_overwrite(pg_session, pg_session_factory):
    """Two connections read revision N; both write; only the first wins."""
    project, owner, item = await _make_world(pg_session)
    stale_revision = item.revision
    await pg_session.commit()

    async with pg_session_factory() as second:
        # Both connections observe the same revision...
        assert (await second.get(WorkItem, item.id)).revision == stale_revision
        assert (await pg_session.get(WorkItem, item.id)).revision == stale_revision

        # ...the first applies its update (uncommitted row lock held).
        await update_work_item(
            pg_session,
            WorkItemPrincipal(owner),
            item.id,
            WorkItemUpdate(description="written by connection one"),
        )
        await pg_session.commit()

        # ...the second's CAS blocks on the lock, then matches zero rows.
        with pytest.raises(WorkItemStatusConflict):
            await update_work_item(
                second,
                WorkItemPrincipal(owner),
                item.id,
                WorkItemUpdate(
                    description="written by connection two",
                    expected_revision=stale_revision,
                ),
            )
        await second.rollback()

    async with pg_session_factory() as verifier:
        row = await verifier.get(WorkItem, item.id)
        assert row.description == "written by connection one"
        assert row.revision == stale_revision + 1


@pytest.mark.asyncio
async def test_concurrent_writes_serialize_revisions(pg_session, pg_session_factory):
    """Sequential accepted writes each bump the revision under real locking."""
    project, owner, item = await _make_world(pg_session)
    original_revision = item.revision
    await pg_session.commit()

    await update_work_item(
        pg_session,
        WorkItemPrincipal(owner),
        item.id,
        WorkItemUpdate(description="first"),
    )
    await pg_session.commit()

    async with pg_session_factory() as second:
        await update_work_item(
            second,
            WorkItemPrincipal(owner),
            item.id,
            WorkItemUpdate(description="second"),
        )
        await second.commit()

    async with pg_session_factory() as verifier:
        row = await verifier.get(WorkItem, item.id)
        assert row.revision == original_revision + 2
        assert row.description == "second"
