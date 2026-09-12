"""Real-PostgreSQL verification of atomic batch transitions (A26).

The dedicated ``PUT /work-items/bulk/status`` endpoint must be all-or-nothing:
one failing target leaves every target untouched, and two racing batch
transitions cannot both win the same compare-and-set.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.status import (
    BatchStatusTransitionRejected,
    change_work_items_status,
)


async def _make_batch(
    db: AsyncSession, count: int, *, statuses: list[str] | None = None
) -> tuple[Project, User, list[WorkItem]]:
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
    items = []
    for index in range(count):
        status = statuses[index] if statuses else "needs_triage"
        item = WorkItem(
            title=f"PG batch {uuid.uuid4().hex[:6]}-{index}",
            project_id=project.id,
            reporter_id=owner.id,
            status=status,
        )
        db.add(item)
        items.append(item)
    await db.flush()
    return project, owner, items


@pytest.mark.asyncio
async def test_one_invalid_target_rolls_back_all(pg_session, pg_session_factory):
    """done -> in_progress is invalid; the other two must not move either."""
    project, owner, items = await _make_batch(
        pg_session, 3, statuses=["done", "needs_triage", "needs_triage"]
    )
    await pg_session.commit()
    target_ids = [item.id for item in items]

    with pytest.raises(BatchStatusTransitionRejected):
        await change_work_items_status(
            pg_session, owner, target_ids, "in_progress"
        )
    await pg_session.rollback()

    async with pg_session_factory() as verifier:
        rows = (
            await verifier.execute(select(WorkItem).where(WorkItem.id.in_(target_ids)))
        ).scalars().all()
        assert sorted(row.status for row in rows) == ["done", "needs_triage", "needs_triage"]


@pytest.mark.asyncio
async def test_racing_batches_cannot_both_win(pg_session, pg_session_factory):
    """Two connections run the same CAS batch; exactly one may commit."""
    project, owner, items = await _make_batch(pg_session, 2)
    revisions = {item.id: item.revision for item in items}
    await pg_session.commit()
    target_ids = [item.id for item in items]

    results: list[str] = []

    await change_work_items_status(
        pg_session,
        owner,
        target_ids,
        "ready_for_planning",
        expected_revisions=revisions,
    )
    await pg_session.commit()
    results.append("first")

    async with pg_session_factory() as second:
        try:
            await change_work_items_status(
                second,
                owner,
                target_ids,
                "done",
                expected_revisions=revisions,
            )
            await second.commit()
            results.append("second")
        except BatchStatusTransitionRejected as exc:
            await second.rollback()
            assert exc.has_revision_conflict
            results.append("second-conflict")

    assert results == ["first", "second-conflict"]

    async with pg_session_factory() as verifier:
        rows = (
            await verifier.execute(select(WorkItem).where(WorkItem.id.in_(target_ids)))
        ).scalars().all()
        assert all(row.status == "ready_for_planning" for row in rows)
        assert all(row.revision == revisions[row.id] + 1 for row in rows)
