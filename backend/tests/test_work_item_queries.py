"""Read-side query builder and subtree performance tests."""

import uuid

import pytest
from sqlalchemy import event

from app.models.user import UserRole
from app.models.work_item import WorkItem, WorkItemStatus
from app.work_items.queries import list_work_items_query, tree_work_items_query


@pytest.mark.asyncio
async def test_list_query_applies_visibility_filters_and_limit(
    db_session, seed_user, seed_project
):
    visible_bug = WorkItem(
        title="Visible bug",
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        type="bug",
    )
    visible_task = WorkItem(
        title="Visible task",
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        type="task",
    )
    db_session.add_all([visible_bug, visible_task])
    await db_session.flush()

    result = await db_session.execute(
        list_work_items_query(
            seed_user,
            project_id=seed_project.id,
            type_filter="bug",
            limit=1,
        )
    )

    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].title == "Visible bug"


@pytest.mark.asyncio
async def test_list_query_supports_admin_and_all_optional_filters(
    db_session, seed_user, seed_project
):
    owner_id = uuid.uuid4()
    item = WorkItem(
        title="Fully filtered item",
        portfolio_id=uuid.uuid4(),
        team_id=uuid.uuid4(),
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        owner_id=owner_id,
        status="in_progress",
        type="bug",
    )
    db_session.add(item)
    await db_session.flush()
    seed_user.role = UserRole.admin.value

    result = await db_session.execute(
        list_work_items_query(
            seed_user,
            portfolio_id=item.portfolio_id,
            team_id=item.team_id,
            project_id=item.project_id,
            status_filter=item.status,
            type_filter=item.type,
            owner_id=owner_id,
            limit=5,
        )
    )

    assert [row.id for row in result.scalars().all()] == [item.id]


@pytest.mark.asyncio
async def test_tree_query_is_cycle_safe(db_session, seed_user, seed_project):
    root_id = uuid.uuid4()
    child_id = uuid.uuid4()
    root = WorkItem(
        id=root_id,
        title="Cycle root",
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        parent_id=child_id,
    )
    child = WorkItem(
        id=child_id,
        title="Cycle child",
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        parent_id=root_id,
    )
    db_session.add_all([root, child])
    await db_session.flush()

    result = await db_session.execute(tree_work_items_query(root_id))

    assert [item.id for item in result.scalars().all()] == [root_id, child_id]


@pytest.mark.asyncio
async def test_tree_query_reads_deep_tree_with_bounded_sql(
    db_session, seed_user, seed_project
):
    item_ids = [uuid.uuid4() for _ in range(100)]
    items = [
        WorkItem(
            id=item_id,
            title=f"Tree item {index}",
            project_id=seed_project.id,
            reporter_id=seed_user.id,
            parent_id=item_ids[index - 1] if index else None,
            status=WorkItemStatus.needs_triage.value,
        )
        for index, item_id in enumerate(item_ids)
    ]
    db_session.add_all(items)
    await db_session.flush()

    queries: list[str] = []
    bind = db_session.sync_session.bind

    def count_query(*args):
        queries.append(args[2])

    event.listen(bind, "before_cursor_execute", count_query)
    try:
        result = await db_session.execute(tree_work_items_query(item_ids[0]))
        rows = result.scalars().all()
    finally:
        event.remove(bind, "before_cursor_execute", count_query)

    assert len(rows) == 100
    assert rows[0].id == item_ids[0]
    assert rows[-1].id == item_ids[-1]
    # Relationship select-in loading adds a few fixed statements, but tree
    # depth must not turn into one SQL query per level.
    assert len(queries) <= 10
