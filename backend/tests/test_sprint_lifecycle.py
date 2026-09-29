"""Sprint lifecycle tests (JR-U04): start/complete endpoints."""

import uuid

import httpx
import pytest
from sqlalchemy import select

from app.models.sprint import SprintItem
from app.models.sprint_snapshot import SprintSnapshot
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _make_sprint(c, pid: str, name: str) -> dict:
    r = await c.post("/api/v1/sprints/", json={"project_id": pid, "name": name})
    assert r.status_code == 201, r.text
    return r.json()


async def _make_item(c, pid: str, title: str) -> dict:
    r = await c.post("/api/v1/work-items/", json={"title": title, "project_id": pid})
    assert r.status_code == 201, r.text
    return r.json()


async def _add_member(c, sid: str, wi_id: str) -> None:
    r = await c.post(f"/api/v1/sprints/{sid}/items", json={"work_item_id": wi_id})
    assert r.status_code == 201, r.text


@pytest.mark.asyncio
async def test_second_active_sprint_in_project_is_rejected(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        first = await _make_sprint(c, pid, "Sprint 1")
        second = await _make_sprint(c, pid, "Sprint 2")

        r = await c.post(f"/api/v1/sprints/{first['id']}/start")
        assert r.status_code == 200
        assert r.json()["status"] == "active"

        r = await c.post(f"/api/v1/sprints/{second['id']}/start")
        assert r.status_code == 409
        assert "进行中" in r.json()["detail"]

        # After completing the first sprint, the second one can start.
        r = await c.post(
            f"/api/v1/sprints/{first['id']}/complete",
            json={"move_unfinished": "backlog"},
        )
        assert r.status_code == 200
        r = await c.post(f"/api/v1/sprints/{second['id']}/start")
        assert r.status_code == 200
        assert r.json()["status"] == "active"


@pytest.mark.asyncio
async def test_start_requires_planning_status(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        sprint = await _make_sprint(c, pid, "Sprint X")
        await c.post(f"/api/v1/sprints/{sprint['id']}/start")
        # Already active: starting again is rejected.
        r = await c.post(f"/api/v1/sprints/{sprint['id']}/start")
        assert r.status_code == 409


@pytest.mark.asyncio
async def test_complete_moves_unfinished_to_backlog(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        sprint = await _make_sprint(c, pid, "Sprint B")
        done_wi = await _make_item(c, pid, "done task")
        open_wi = await _make_item(c, pid, "open task")
        await _add_member(c, sprint["id"], done_wi["id"])
        await _add_member(c, sprint["id"], open_wi["id"])

        item = await db_session.get(WorkItem, uuid.UUID(done_wi["id"]))
        item.status = "done"
        await db_session.flush()

        await c.post(f"/api/v1/sprints/{sprint['id']}/start")
        r = await c.post(
            f"/api/v1/sprints/{sprint['id']}/complete",
            json={"move_unfinished": "backlog"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["completed_items"] == 1
        assert body["unfinished_items"] == 1
        assert body["moved_items"] == 0
        assert body["snapshot_date"] is not None

        # Sprint closed; unfinished membership cleared; done membership kept.
        r = await c.get(f"/api/v1/sprints/{sprint['id']}")
        assert r.json()["status"] == "completed"
        items = (await c.get(f"/api/v1/sprints/{sprint['id']}/items")).json()
        assert [i["work_item_id"] for i in items] == [done_wi["id"]]
        for wi_id in (done_wi["id"], open_wi["id"]):
            r = await c.get(f"/api/v1/work-items/{wi_id}")
            assert r.status_code == 200

        snapshot = await db_session.scalar(
            select(SprintSnapshot).where(
                SprintSnapshot.sprint_id == uuid.UUID(sprint["id"])
            )
        )
        assert snapshot is not None
        assert snapshot.total_items == 2
        assert snapshot.completed_items == 1


@pytest.mark.asyncio
async def test_complete_moves_unfinished_to_next_sprint(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        sprint = await _make_sprint(c, pid, "Sprint C")
        nxt = await _make_sprint(c, pid, "Sprint D")
        done_wi = await _make_item(c, pid, "done task")
        open_wi = await _make_item(c, pid, "carry-over task")
        shared_wi = await _make_item(c, pid, "already planned ahead")
        shared_uuid = uuid.UUID(shared_wi["id"])
        await _add_member(c, sprint["id"], done_wi["id"])
        await _add_member(c, sprint["id"], open_wi["id"])
        await _add_member(c, sprint["id"], shared_wi["id"])
        # The shared item is already a member of the next sprint. The API
        # rejects a second planning/active membership (JR-M09), so seed the
        # membership row directly to model a pre-planned carry-over.
        db_session.add(
            SprintItem(sprint_id=uuid.UUID(nxt["id"]), work_item_id=shared_uuid)
        )
        await db_session.flush()

        item = await db_session.get(WorkItem, uuid.UUID(done_wi["id"]))
        item.status = "done"
        await db_session.flush()

        await c.post(f"/api/v1/sprints/{sprint['id']}/start")
        r = await c.post(
            f"/api/v1/sprints/{sprint['id']}/complete",
            json={"move_unfinished": "next_sprint", "next_sprint_id": nxt["id"]},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["completed_items"] == 1
        assert body["unfinished_items"] == 2
        assert body["moved_items"] == 1  # shared one was deduped, not double-counted

        next_items = (await c.get(f"/api/v1/sprints/{nxt['id']}/items")).json()
        carried = {i["work_item_id"] for i in next_items}
        assert carried == {open_wi["id"], shared_wi["id"]}
        old_items = (await c.get(f"/api/v1/sprints/{sprint['id']}/items")).json()
        # Only the done item's membership remains in the completed sprint.
        assert [i["work_item_id"] for i in old_items] == [done_wi["id"]]


@pytest.mark.asyncio
async def test_complete_rejects_bad_settlement_targets(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        sprint = await _make_sprint(c, pid, "Sprint E")
        await c.post(f"/api/v1/sprints/{sprint['id']}/start")

        # Missing next_sprint_id.
        r = await c.post(
            f"/api/v1/sprints/{sprint['id']}/complete",
            json={"move_unfinished": "next_sprint"},
        )
        assert r.status_code == 422
        assert "下一个迭代" in r.json()["detail"]

        # Unknown sprint id.
        r = await c.post(
            f"/api/v1/sprints/{sprint['id']}/complete",
            json={
                "move_unfinished": "next_sprint",
                "next_sprint_id": str(uuid.uuid4()),
            },
        )
        assert r.status_code == 422

        # Cross-project next sprint.
        from app.models.project import Project

        other = Project(name="Other Project", key="OTH", owner_id=seed_project.owner_id)
        db_session.add(other)
        await db_session.flush()
        other_id = str(other.id)
        r = await c.post(
            f"/api/v1/sprints/{sprint['id']}/complete",
            json={"move_unfinished": "next_sprint", "next_sprint_id": other_id},
        )
        assert r.status_code == 422

        # Invalid move_unfinished value.
        r = await c.post(
            f"/api/v1/sprints/{sprint['id']}/complete",
            json={"move_unfinished": "nowhere"},
        )
        assert r.status_code == 422


@pytest.mark.asyncio
async def test_complete_requires_active_sprint(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        sprint = await _make_sprint(c, pid, "Sprint F")
        r = await c.post(
            f"/api/v1/sprints/{sprint['id']}/complete",
            json={"move_unfinished": "backlog"},
        )
        assert r.status_code == 409
        assert "进行中的迭代" in r.json()["detail"]
