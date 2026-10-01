"""Project row locks serialize concurrent dependency graph mutations."""

import asyncio
import uuid

import pytest
from sqlalchemy import select

from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemLink
from app.work_items.dependencies import WorkItemLinkConflict, create_work_item_link


@pytest.mark.asyncio
async def test_concurrent_opposite_edges_cannot_both_commit(pg_session, pg_session_factory):
    owner = User(
        username=f"dep-{uuid.uuid4().hex[:8]}",
        email=f"dep-{uuid.uuid4().hex[:8]}@example.test",
    )
    pg_session.add(owner)
    await pg_session.flush()
    project = Project(
        name="Dependency race",
        key=f"D{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    pg_session.add(project)
    await pg_session.flush()
    first = WorkItem(title="First", project_id=project.id, reporter_id=owner.id)
    second = WorkItem(title="Second", project_id=project.id, reporter_id=owner.id)
    pg_session.add_all([first, second])
    await pg_session.flush()
    first_id, second_id = first.id, second.id
    await pg_session.commit()

    async def try_edge(source_id, target_id):
        async with pg_session_factory() as writer:
            source = await writer.get(WorkItem, source_id)
            target = await writer.get(WorkItem, target_id)
            try:
                await create_work_item_link(writer, source, target, "blocks")
                await writer.commit()
                return "created"
            except WorkItemLinkConflict:
                await writer.rollback()
                return "rejected"

    outcomes = await asyncio.gather(
        try_edge(first_id, second_id),
        try_edge(second_id, first_id),
    )
    assert sorted(outcomes) == ["created", "rejected"]

    links = (
        await pg_session.execute(
            select(WorkItemLink).where(
                WorkItemLink.link_type == "blocks",
                WorkItemLink.source_id.in_((first_id, second_id)),
                WorkItemLink.target_id.in_((first_id, second_id)),
            )
        )
    ).scalars().all()
    assert len(links) == 1
