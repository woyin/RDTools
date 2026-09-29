"""JR-M02: epic / story / subtask type hierarchy rules.

Each hierarchy rule from the task card gets a positive and a negative
case through the governed write path (HTTP create / update):

- ``epic`` must not have a parent;
- ``subtask`` must have a parent, and that parent may not be a
  ``subtask`` or an ``epic``;
- every other type may have no parent or an ``epic`` parent;
- parent and child share the project;
- cycles are rejected;
- changing the type or the parent re-validates the hierarchy.
"""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _create(
    client,
    project_id: uuid.UUID,
    item_type: str = "task",
    parent_id: uuid.UUID | None = None,
):
    payload: dict = {
        "title": f"层级事项 {item_type}",
        "project_id": str(project_id),
        "type": item_type,
    }
    if parent_id is not None:
        payload["parent_id"] = str(parent_id)
    return await client.post("/api/v1/work-items", json=payload)


async def _update(client, item_id: uuid.UUID, **fields) -> None:
    return await client.put(f"/api/v1/work-items/{item_id}", json=fields)


@pytest.mark.asyncio
async def test_epic_can_be_root_but_not_nested(client, seed_project):
    root = await _create(client, seed_project.id, "epic")
    assert root.status_code == 201, root.text

    nested = await _create(client, seed_project.id, "epic", root.json()["id"])
    assert nested.status_code == 422
    assert "epic" in nested.json()["detail"]


@pytest.mark.asyncio
async def test_subtask_requires_a_non_epic_non_subtask_parent(client, seed_project):
    orphan = await _create(client, seed_project.id, "subtask")
    assert orphan.status_code == 422
    assert "必须有父事项" in orphan.json()["detail"]

    epic = (await _create(client, seed_project.id, "epic")).json()
    under_epic = await _create(client, seed_project.id, "subtask", epic["id"])
    assert under_epic.status_code == 422
    assert "不能是 subtask 或 epic" in under_epic.json()["detail"]

    story_parent = (await _create(client, seed_project.id, "story", epic["id"])).json()
    parent_subtask = await _create(
        client, seed_project.id, "subtask", story_parent["id"]
    )
    assert parent_subtask.status_code == 201, parent_subtask.text
    under_subtask = await _create(
        client, seed_project.id, "subtask", parent_subtask.json()["id"]
    )
    assert under_subtask.status_code == 422
    assert "不能是 subtask 或 epic" in under_subtask.json()["detail"]

    ok = await _create(client, seed_project.id, "subtask", story_parent["id"])
    assert ok.status_code == 201, ok.text
    assert ok.json()["parent_id"] == story_parent["id"]


@pytest.mark.asyncio
async def test_other_types_accept_only_epic_parents(client, seed_project):
    epic = (await _create(client, seed_project.id, "epic")).json()
    task_parent = (await _create(client, seed_project.id, "task")).json()

    under_epic = await _create(client, seed_project.id, "requirement", epic["id"])
    assert under_epic.status_code == 201, under_epic.text

    no_parent = await _create(client, seed_project.id, "story")
    assert no_parent.status_code == 201, no_parent.text

    under_task = await _create(client, seed_project.id, "bug", task_parent["id"])
    assert under_task.status_code == 422
    assert "只能是 epic" in under_task.json()["detail"]


@pytest.mark.asyncio
async def test_parent_must_live_in_the_same_project(
    client, db_session, seed_project, seed_user
):
    from app.models.project import Project

    other = Project(
        name="Other Project",
        key=f"P{uuid.uuid4().hex[:6].upper()}",
        owner_id=seed_user.id,
    )
    db_session.add(other)
    await db_session.flush()

    epic_in_other = (await _create(client, other.id, "epic")).json()
    cross = await _create(client, seed_project.id, "story", epic_in_other["id"])
    assert cross.status_code == 422
    assert "同一项目" in cross.json()["detail"]


@pytest.mark.asyncio
async def test_cycle_detection_walks_the_parent_chain(db_session, seed_project):
    """Defense-in-depth: the walk fires on incoherent (legacy) state.

    Under the current rules no compliant write can close a cycle, but the
    guard protects future rule changes; exercise it directly on crafted
    rows that only legacy data could contain (epic with a parent, task
    under a non-epic).
    """

    from fastapi import HTTPException

    from app.models.work_item import WorkItem
    from app.work_items.hierarchy import validate_type_hierarchy

    loop_tail = WorkItem(title="环尾", type="task", project_id=seed_project.id)
    loop_epic = WorkItem(
        title="环 epic", type="epic", project_id=seed_project.id
    )
    db_session.add_all([loop_tail, loop_epic])
    await db_session.flush()
    loop_tail.parent_id = loop_epic.id
    loop_epic.parent_id = loop_tail.id
    await db_session.flush()

    with pytest.raises(HTTPException) as exc_info:
        await validate_type_hierarchy(
            db_session,
            item_type="task",
            parent_id=loop_epic.id,
            project_id=seed_project.id,
            work_item_id=loop_tail.id,
        )
    assert "成环" in exc_info.value.detail


@pytest.mark.asyncio
async def test_changing_the_type_revalidates_the_hierarchy(client, seed_project):
    epic = (await _create(client, seed_project.id, "epic")).json()
    nested = (await _create(client, seed_project.id, "story", epic["id"])).json()

    turned_epic = await _update(client, nested["id"], type="epic")
    assert turned_epic.status_code == 422
    assert "epic" in turned_epic.json()["detail"]

    turned_subtask = await _update(client, nested["id"], type="subtask")
    assert turned_subtask.status_code == 422
    assert "不能是 subtask 或 epic" in turned_subtask.json()["detail"]

    # A type change that keeps the hierarchy legal succeeds.
    to_subtask_parent = (await _create(client, seed_project.id, "story", epic["id"])).json()
    relabeled = await _update(client, to_subtask_parent["id"], type="requirement")
    assert relabeled.status_code == 200, relabeled.text
    assert relabeled.json()["type"] == "requirement"


@pytest.mark.asyncio
async def test_moving_a_parent_revalidates_the_hierarchy(client, seed_project):
    epic = (await _create(client, seed_project.id, "epic")).json()
    other_epic = (await _create(client, seed_project.id, "epic")).json()
    plain_task = (await _create(client, seed_project.id, "task")).json()
    story = (await _create(client, seed_project.id, "story", epic["id"])).json()

    # Legal move: story re-hangs under another epic.
    moved = await _update(client, story["id"], parent_id=other_epic["id"])
    assert moved.status_code == 200, moved.text

    # Illegal move: the same story under a plain task.
    demoted = await _update(client, story["id"], parent_id=plain_task["id"])
    assert demoted.status_code == 422
    assert "只能是 epic" in demoted.json()["detail"]
