"""Cross-entry-point invariants for project work item dependencies."""

import pytest

from app.models.work_item import WorkItem, WorkItemLink
from app.work_items.status import (
    BatchStatusTransitionRejected,
    WorkItemStatusRejected,
    change_work_item_status,
    change_work_items_status,
)


async def _item(db_session, seed_project, seed_user, title: str) -> WorkItem:
    item = WorkItem(
        title=title,
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        status="needs_triage",
    )
    db_session.add(item)
    await db_session.flush()
    return item


@pytest.mark.asyncio
async def test_project_policy_rejects_starting_item_with_open_blocker(
    db_session, seed_user, seed_project
):
    seed_project.block_on_dependencies = True
    blocker = await _item(db_session, seed_project, seed_user, "Secret blocker title")
    dependent = await _item(db_session, seed_project, seed_user, "Dependent")
    db_session.add(WorkItemLink(source_id=blocker.id, target_id=dependent.id, link_type="blocks"))
    await db_session.flush()

    with pytest.raises(WorkItemStatusRejected, match="存在未完成的前置事项") as exc:
        await change_work_item_status(db_session, seed_user, dependent.id, "in_progress")

    assert "Secret blocker title" not in str(exc.value)
    assert dependent.status == "needs_triage"


@pytest.mark.asyncio
async def test_batch_policy_rejects_blocked_item_atomically(
    db_session, seed_user, seed_project
):
    seed_project.block_on_dependencies = True
    blocker = await _item(db_session, seed_project, seed_user, "Blocker")
    blocked = await _item(db_session, seed_project, seed_user, "Blocked")
    free = await _item(db_session, seed_project, seed_user, "Free")
    db_session.add(WorkItemLink(source_id=blocker.id, target_id=blocked.id, link_type="blocks"))
    await db_session.flush()

    with pytest.raises(BatchStatusTransitionRejected) as exc:
        await change_work_items_status(
            db_session, seed_user, [blocked.id, free.id], "in_progress"
        )

    assert len(exc.value.failures) == 1
    assert exc.value.failures[0].work_item_id == blocked.id
    assert blocked.status == free.status == "needs_triage"


@pytest.mark.asyncio
async def test_default_policy_keeps_status_flow_open_with_blocker(
    db_session, seed_user, seed_project
):
    blocker = await _item(db_session, seed_project, seed_user, "Blocker")
    dependent = await _item(db_session, seed_project, seed_user, "Dependent")
    db_session.add(WorkItemLink(source_id=blocker.id, target_id=dependent.id, link_type="blocks"))
    await db_session.flush()

    updated = await change_work_item_status(
        db_session, seed_user, dependent.id, "in_progress"
    )

    assert updated.status == "in_progress"


@pytest.mark.asyncio
async def test_done_blocker_allows_transition_when_policy_is_enabled(
    db_session, seed_user, seed_project
):
    seed_project.block_on_dependencies = True
    blocker = await _item(db_session, seed_project, seed_user, "Completed blocker")
    blocker.status = "done"
    dependent = await _item(db_session, seed_project, seed_user, "Dependent")
    db_session.add(WorkItemLink(source_id=blocker.id, target_id=dependent.id, link_type="blocks"))
    await db_session.flush()

    updated = await change_work_item_status(
        db_session, seed_user, dependent.id, "in_progress"
    )

    assert updated.status == "in_progress"
