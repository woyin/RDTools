"""JR-M09: sprint items are pure membership of work items.

Covers the task-card acceptance points that are not already asserted by
the migration round-trip test or the adapted test_sprints_api.py:

- a work item may sit in at most one planning/active sprint (409 on the
  second in-flight sprint, adding to a completed sprint still works);
- sprint reports keep their fixed-dataset semantics: velocity counts the
  story points of work items in the done/closed buckets.
"""

import httpx
import pytest
from datetime import date

from app.models.sprint import Sprint, SprintItem
from app.models.sprint_snapshot import SprintSnapshot
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_second_in_flight_sprint_membership_conflicts(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        wi_res = await c.post("/api/v1/work-items/", json={
            "title": "跨迭代事项", "project_id": pid,
        })
        wi_id = wi_res.json()["id"]

        async def _sprint(name: str, status: str) -> str:
            r = await c.post("/api/v1/sprints/", json={
                "project_id": pid, "name": name,
            })
            assert r.status_code == 201
            sid = r.json()["id"]
            # Create ignores the status field; set it explicitly.
            r = await c.put(f"/api/v1/sprints/{sid}", json={"status": status})
            assert r.status_code == 200
            assert r.json()["status"] == status
            return sid

        first = await _sprint("迭代一", "active")
        second = await _sprint("迭代二", "planning")
        closed = await _sprint("旧迭代", "completed")

        r = await c.post(f"/api/v1/sprints/{first}/items", json={
            "work_item_id": wi_id,
        })
        assert r.status_code == 201

        # The same item cannot join a second in-flight sprint.
        r = await c.post(f"/api/v1/sprints/{second}/items", json={
            "work_item_id": wi_id,
        })
        assert r.status_code == 409

        # Finished sprints may still take it (historical membership).
        r = await c.post(f"/api/v1/sprints/{closed}/items", json={
            "work_item_id": wi_id,
        })
        assert r.status_code == 201, r.text


@pytest.mark.asyncio
async def test_velocity_report_counts_work_item_story_points(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    owner = seed_project.owner_id

    sprint = Sprint(
        project_id=seed_project.id,
        name="固定数据集迭代",
        status="completed",
    )
    db_session.add(sprint)
    await db_session.flush()

    async def _member(title: str, status: str, points: float | None) -> WorkItem:
        wi = WorkItem(
            project_id=seed_project.id,
            title=title,
            type="task",
            status=status,
            priority="medium",
            story_points=points,
            reporter_id=owner,
        )
        db_session.add(wi)
        await db_session.flush()
        db_session.add(SprintItem(sprint_id=sprint.id, work_item_id=wi.id))
        return wi

    # Fixed dataset: done 5 + closed 3 count; in_progress 8 does not.
    done = await _member("已完成条目", "done", 5)
    closed = await _member("关闭条目", "closed", 3)
    doing = await _member("进行中条目", "in_progress", 8)
    db_session.add(SprintSnapshot(
        sprint_id=sprint.id,
        snapshot_date=date(2026, 9, 29),
        total_items=3,
        completed_items=0,
        total_points=16,
        completed_points=0,
        snapshot_items=[
            {"work_item_id": str(item.id), "story_points": item.story_points, "category": "todo"}
            for item in (done, closed, doing)
        ],
    ))
    db_session.add(SprintSnapshot(
        sprint_id=sprint.id,
        snapshot_date=date(2026, 9, 30),
        total_items=3,
        completed_items=2,
        total_points=16,
        completed_points=8,
        snapshot_items=[
            {"work_item_id": str(done.id), "story_points": 5, "category": "done"},
            {"work_item_id": str(closed.id), "story_points": 3, "category": "done"},
            {"work_item_id": str(doing.id), "story_points": 8, "category": "in_progress"},
        ],
    ))
    await db_session.commit()

    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/sprints/projects/{pid}/velocity")
        assert r.status_code == 200
        points = {p["sprint_name"]: p["completed_points"] for p in r.json()["sprints"]}
        assert points["固定数据集迭代"] == 8
