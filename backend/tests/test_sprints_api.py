"""Sprints API tests: CRUD, sprint items, board."""


import httpx
import pytest

from app.core.deps import get_current_user
from app.models.user import User


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_sprint_items_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create sprint
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "Sprint A",
        })
        sid = r.json()["id"]

        # Add item (JR-M09: sprint items are pure membership of a real work item)
        wi_res = await c.post("/api/v1/work-items/", json={
            "title": "Sprint task",
            "project_id": pid,
        })
        assert wi_res.status_code == 201
        wi_id = wi_res.json()["id"]

        r = await c.post(f"/api/v1/sprints/{sid}/items", json={
            "work_item_id": wi_id,
        })
        assert r.status_code == 201
        item_id = r.json()["id"]
        assert r.json()["work_item_id"] == wi_id
        assert r.json()["title"] == "Sprint task"

        # List items
        r = await c.get(f"/api/v1/sprints/{sid}/items")
        assert r.status_code == 200
        assert any(i["id"] == item_id for i in r.json())

        # Update item membership fields (assignee/reviewer only)
        r = await c.put(f"/api/v1/sprints/{sid}/items/{item_id}", json={
            "assignee_id": str(seed_project.owner_id),
        })
        assert r.status_code == 200
        assert r.json()["assignee_id"] == str(seed_project.owner_id)

        # Duplicate membership in the same sprint is rejected (JR-M09)
        dup = await c.post(f"/api/v1/sprints/{sid}/items", json={
            "work_item_id": wi_id,
        })
        assert dup.status_code == 422


@pytest.mark.asyncio
async def test_sprint_board(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "Board Sprint",
        })
        sid = r.json()["id"]

        r = await c.get(f"/api/v1/sprints/{sid}/board")
        assert r.status_code == 200
        assert "board" in r.json()


@pytest.mark.asyncio
async def test_sprint_delete(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "To Delete",
        })
        sid = r.json()["id"]

        r = await c.delete(f"/api/v1/sprints/{sid}")
        assert r.status_code == 204

        r = await c.get(f"/api/v1/sprints/{sid}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_sprint_mutations_require_project_permissions(
    db_session, app_client, seed_project
):
    """Read/edit/delete endpoints must enforce the action they perform."""
    outsider = User(username="sprint-outsider", email="sprint-outsider@example.test")
    db_session.add(outsider)
    await db_session.flush()

    async with await _client(app_client) as owner_client:
        created = await owner_client.post(
            "/api/v1/sprints/",
            json={"project_id": str(seed_project.id), "name": "Protected sprint"},
        )
    sprint_id = created.json()["id"]
    app_client.dependency_overrides[get_current_user] = lambda: outsider

    try:
        async with await _client(app_client) as client:
            update = await client.put(
                f"/api/v1/sprints/{sprint_id}", json={"name": "tampered"}
            )
            delete = await client.delete(f"/api/v1/sprints/{sprint_id}")
    finally:
        app_client.dependency_overrides.clear()

    assert update.status_code == 403
    assert delete.status_code == 403


# ---------------------------------------------------------------------------
# T03: Field ownership separation and one-way projection
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sprint_item_projects_work_item_title_and_description(db_session, app_client, seed_project):
    """T03: WorkItem is single source of truth for business title and description."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # 1. Create a WorkItem
        wi_res = await c.post("/api/v1/work-items/", json={
            "title": "原始业务事项标题",
            "description": "原始业务详细描述",
            "project_id": pid,
            "type": "requirement",
        })
        assert wi_res.status_code == 201
        wi = wi_res.json()
        wi_id = wi["id"]

        # 2. Create a Sprint and link SprintItem
        sprint_res = await c.post("/api/v1/sprints/", json={
            "project_id": pid,
            "name": "投影验证迭代",
        })
        assert sprint_res.status_code == 201
        sid = sprint_res.json()["id"]

        item_res = await c.post(f"/api/v1/sprints/{sid}/items", json={
            "work_item_id": wi_id,
            "item_type": "requirement",
            "title": "初始抓取标题",
        })
        assert item_res.status_code == 201
        item_id = item_res.json()["id"]
        assert item_res.json()["title"] == "原始业务事项标题"

        # 3. Update the WorkItem's title and description via WorkItem API
        update_wi_res = await c.put(f"/api/v1/work-items/{wi_id}", json={
            "title": "更新后的业务事项标题",
            "description": "更新后的业务详细描述",
            "expected_revision": wi["revision"],
        })
        assert update_wi_res.status_code == 200

        # 4. List sprint items and check that the updated title/description project cleanly
        list_res = await c.get(f"/api/v1/sprints/{sid}/items")
        assert list_res.status_code == 200
        items = list_res.json()
        target = next(i for i in items if i["id"] == item_id)
        assert target["title"] == "更新后的业务事项标题"
        assert target["description"] == "更新后的业务详细描述"
        assert target["work_item_revision"] == update_wi_res.json()["revision"]


@pytest.mark.asyncio
async def test_sprint_item_assignee_change_does_not_modify_work_item_owner(db_session, app_client, seed_project):
    """T03: Changing SprintItem assignee does not alter WorkItem owner."""
    pid = str(seed_project.id)

    # Create a second active project member user
    user2 = User(username="executor-user", email="executor@example.test", is_active=True)
    db_session.add(user2)
    await db_session.flush()

    from app.models.team import ProjectMember
    db_session.add(ProjectMember(project_id=seed_project.id, user_id=user2.id, role="developer"))
    await db_session.flush()

    async with await _client(app_client) as c:
        # Create work item with seed_project owner
        wi_res = await c.post("/api/v1/work-items/", json={
            "title": "保持 owner 不变事项",
            "project_id": pid,
            "owner_id": str(seed_project.owner_id),
        })
        wi = wi_res.json()
        wi_id = wi["id"]

        sprint_res = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "执行者分配迭代",
        })
        sid = sprint_res.json()["id"]

        item_res = await c.post(f"/api/v1/sprints/{sid}/items", json={
            "work_item_id": wi_id,
            "item_type": "task",
            "title": "事项任务",
        })
        item_id = item_res.json()["id"]

        # Assign executor on sprint item
        update_item_res = await c.put(f"/api/v1/sprints/{sid}/items/{item_id}", json={
            "assignee_id": str(user2.id),
        })
        assert update_item_res.status_code == 200
        assert update_item_res.json()["assignee_id"] == str(user2.id)

        # WorkItem owner must remain seed_project.owner_id!
        get_wi = await c.get(f"/api/v1/work-items/{wi_id}")
        assert get_wi.status_code == 200
        assert get_wi.json()["owner_id"] == str(seed_project.owner_id)
        assert get_wi.json()["owner_id"] != str(user2.id)


@pytest.mark.asyncio
async def test_sprint_item_done_status_does_not_mark_work_item_released(db_session, app_client, seed_project):
    """T03: Completing a sprint item (done) does not bypass delivery governance or release work item."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        wi_res = await c.post("/api/v1/work-items/", json={
            "title": "待交付事项",
            "project_id": pid,
            "status": "in_progress",
        })
        assert wi_res.status_code == 201
        wi_id = wi_res.json()["id"]

        sprint_res = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "完成迭代",
        })
        sid = sprint_res.json()["id"]

        item_res = await c.post(f"/api/v1/sprints/{sid}/items", json={
            "work_item_id": wi_id,
        })
        item_id = item_res.json()["id"]

        # Update the membership (executor) — JR-M09: membership must never
        # touch the work item's delivery status; board reads work item status.
        update_item_res = await c.put(f"/api/v1/sprints/{sid}/items/{item_id}", json={
            "assignee_id": str(seed_project.owner_id),
        })
        assert update_item_res.status_code == 200
        assert update_item_res.json()["work_item_status"] == "in_progress"

        # WorkItem status must NOT be released!
        get_wi = await c.get(f"/api/v1/work-items/{wi_id}")
        assert get_wi.status_code == 200
        assert get_wi.json()["status"] == "in_progress"
        assert get_wi.json()["status"] != "released"


@pytest.mark.asyncio
async def test_unlinked_sprint_items_are_rejected(db_session, app_client, seed_project):
    """JR-M09: sprint items are pure membership; unlinked entries cannot be created."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        sprint_res = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "历史独立计划迭代",
        })
        sid = sprint_res.json()["id"]

        item_res = await c.post(f"/api/v1/sprints/{sid}/items", json={
            "item_type": "task",
            "title": "纯手工迭代条目",
            "description": "未关联任何事项",
        })
        assert item_res.status_code == 422

