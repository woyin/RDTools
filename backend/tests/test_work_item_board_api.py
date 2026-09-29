"""JR-U03: project kanban board API tests."""

import httpx
import pytest

from sqlalchemy import select

from app.models.user import User
from app.models.work_item import WorkItemType


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_item(client, project_id, title, **extra):
    payload = {"title": title, "project_id": project_id, **extra}
    r = await client.post("/api/v1/work-items/", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.asyncio
async def test_board_backlog_mode_returns_unfinished_items_with_columns(
    db_session, app_client, seed_project
):
    async with await _client(app_client) as c:
        first = await _create_item(c, str(seed_project.id), "首件事项")
        bug = await _create_item(
            c, str(seed_project.id), "缺陷项", type=WorkItemType.bug.value, priority="high"
        )
        # Move the bug to in_progress so columns split
        r = await c.patch(
            f"/api/v1/work-items/{bug['id']}/status",
            json={"status": "in_progress", "expected_revision": bug["revision"]},
        )
        assert r.status_code == 200
        # A done item must NOT appear in backlog mode
        done_item = await _create_item(c, str(seed_project.id), "已完成项")
        r = await c.patch(
            f"/api/v1/work-items/{done_item['id']}/status",
            json={"status": "closed", "expected_revision": done_item["revision"]},
        )
        assert r.status_code == 200

        r = await c.get(
            "/api/v1/work-items/board", params={"project": seed_project.key}
        )
        assert r.status_code == 200
        body = r.json()
        assert body["mode"] == "backlog"
        assert body["sprint"] is None
        assert body["project_key"] == seed_project.key

        keys = [col["key"] for col in body["columns"]]
        assert keys == ["todo", "in_progress", "in_review", "done"]
        todo = body["columns"][0]
        assert todo["label"] == "待办"
        assert set(todo["statuses"]) == {
            "needs_triage", "needs_review", "ready_for_planning",
        }
        assert todo["wip_limit"] == 20
        assert body["columns"][1]["wip_limit"] == 10
        assert body["columns"][2]["wip_limit"] == 8
        assert body["columns"][3]["wip_limit"] is None

        item_keys = [item["key"] for item in body["items"]]
        assert first["key"] in item_keys
        assert bug["key"] in item_keys
        assert done_item["key"] not in item_keys


@pytest.mark.asyncio
async def test_board_sprint_mode_shows_active_sprint_items(
    db_session, app_client, seed_project
):
    async with await _client(app_client) as c:
        sprint_res = await c.post(
            "/api/v1/sprints/",
            json={"project_id": str(seed_project.id), "name": "当前迭代"},
        )
        assert sprint_res.status_code == 201, sprint_res.text
        sprint = sprint_res.json()
        # SprintCreate has no status field; activate via the update endpoint.
        act = await c.put(
            f"/api/v1/sprints/{sprint['id']}", json={"status": "active"}
        )
        assert act.status_code == 200, act.text

        in_sprint = await _create_item(c, str(seed_project.id), "迭代内事项")
        r = await c.post(
            f"/api/v1/sprints/{sprint['id']}/items",
            json={"work_item_id": in_sprint["id"]},
        )
        assert r.status_code == 201
        outside = await _create_item(c, str(seed_project.id), "迭代外事项")

        r = await c.get(
            "/api/v1/work-items/board", params={"project": seed_project.key}
        )
        assert r.status_code == 200
        body = r.json()
        assert body["mode"] == "sprint"
        assert body["sprint"] is not None
        assert body["sprint"]["name"] == "当前迭代"
        item_keys = [item["key"] for item in body["items"]]
        assert in_sprint["key"] in item_keys
        assert outside["key"] not in item_keys


@pytest.mark.asyncio
async def test_board_backlog_view_excludes_planned_items(
    db_session, app_client, seed_project
):
    """JR-U04: view=backlog lists unfinished items of no planning/active sprint."""
    async with await _client(app_client) as c:
        active = (await c.post(
            "/api/v1/sprints/",
            json={"project_id": str(seed_project.id), "name": "进行中迭代"},
        )).json()
        await c.put(f"/api/v1/sprints/{active['id']}", json={"status": "active"})
        planning = (await c.post(
            "/api/v1/sprints/",
            json={"project_id": str(seed_project.id), "name": "规划中迭代"},
        )).json()

        in_active = await _create_item(c, str(seed_project.id), "进行中迭代事项")
        r = await c.post(
            f"/api/v1/sprints/{active['id']}/items",
            json={"work_item_id": in_active["id"]},
        )
        assert r.status_code == 201
        in_planning = await _create_item(c, str(seed_project.id), "规划中迭代事项")
        r = await c.post(
            f"/api/v1/sprints/{planning['id']}/items",
            json={"work_item_id": in_planning["id"]},
        )
        assert r.status_code == 201
        unplanned = await _create_item(c, str(seed_project.id), "待办池事项")

        r = await c.get(
            "/api/v1/work-items/board",
            params={"project": seed_project.key, "view": "backlog"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["mode"] == "backlog"
        assert body["sprint"] is None
        keys = [item["key"] for item in body["items"]]
        assert keys == [unplanned["key"]]


@pytest.mark.asyncio
async def test_board_epic_titles_and_usernames(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        epic = await _create_item(c, str(seed_project.id), "登录 epic", type=WorkItemType.epic.value)
        owner_name = (
            await db_session.scalar(
                select(User.username).where(User.id == seed_project.owner_id)
            )
        )
        await _create_item(
            c, str(seed_project.id), "子任务", parent_id=epic["id"],
            owner_id=str(seed_project.owner_id),
        )

        r = await c.get(
            "/api/v1/work-items/board", params={"project": seed_project.key}
        )
        assert r.status_code == 200
        body = r.json()
        assert body["epic_titles"] == {epic["id"]: "登录 epic"}
        assert body["users"] == {str(seed_project.owner_id): owner_name}


@pytest.mark.asyncio
async def test_board_unknown_project_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.get("/api/v1/work-items/board", params={"project": "NOPE-9"})
        assert r.status_code == 404
