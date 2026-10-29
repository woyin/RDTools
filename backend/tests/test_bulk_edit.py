"""JR-U07: atomic bulk edit from search results.

Every item is edited or nothing changes; failures are explained per item.
"""

import uuid

import httpx
import pytest
from sqlalchemy import select

from app.models.component import Component, WorkItemComponent
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem
from app.models.user import User
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_items(c, pid, count=2):
    ids = []
    for i in range(count):
        r = await c.post(
            "/api/v1/work-items/",
            json={"title": f"Bulk edit item {i}", "project_id": pid},
        )
        assert r.status_code in (200, 201), r.text
        ids.append(r.json()["id"])
    return ids


@pytest.mark.asyncio
async def test_bulk_edit_owner_and_priority(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        ids = await _create_items(c, pid)

        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids, "priority": "high"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body) == 2
        assert all(item["priority"] == "high" for item in body)
        assert all(item["revision"] == 2 for item in body)


@pytest.mark.asyncio
async def test_bulk_edit_atomic_no_partial_success(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        ids = await _create_items(c, pid)
        ghost = str(uuid.uuid4())

        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids + [ghost], "priority": "low"},
        )
        assert r.status_code == 422
        errors = r.json()["detail"]["errors"]
        assert [e["id"] for e in errors] == [ghost]
        assert errors[0]["code"] == "not_found"

        # Nothing changed: priorities and revisions untouched.
        for item_id in ids:
            got = await c.get(f"/api/v1/work-items/{item_id}")
            assert got.json()["priority"] == "medium"
            assert got.json()["revision"] == 1


@pytest.mark.asyncio
async def test_bulk_edit_whole_batch_rejected_without_permission(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    other_user = User(username=f"other-{uuid.uuid4().hex[:8]}", email="other@example.com")
    db_session.add(other_user)
    await db_session.flush()
    other_project = Project(name="Other Project", key="OTHR", owner_id=other_user.id)
    db_session.add(other_project)
    await db_session.flush()

    foreign_item = WorkItem(
        title="Foreign item",
        project_id=other_project.id,
        reporter_id=other_user.id,
    )
    db_session.add(foreign_item)
    await db_session.flush()
    foreign_id = str(foreign_item.id)

    async with await _client(app_client) as c:
        ids = await _create_items(c, pid)
        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids + [foreign_id], "priority": "low"},
        )
        assert r.status_code == 422
        errors = r.json()["detail"]["errors"]
        assert [e["id"] for e in errors] == [foreign_id]

        # The permitted items were NOT edited either — no partial success.
        for item_id in ids:
            got = await c.get(f"/api/v1/work-items/{item_id}")
            assert got.json()["priority"] == "medium"


@pytest.mark.asyncio
async def test_bulk_edit_revision_conflict_returns_409(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        ids = await _create_items(c, pid)

        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={
                "ids": ids,
                "priority": "low",
                "expected_revisions": {ids[0]: 99},
            },
        )
        assert r.status_code == 409
        errors = r.json()["detail"]["errors"]
        assert errors[0]["code"] == "revision_conflict"


@pytest.mark.asyncio
async def test_bulk_edit_requires_at_least_one_operation(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        ids = await _create_items(c, pid)
        r = await c.post("/api/v1/work-items/bulk/edit", json={"ids": ids})
        assert r.status_code == 422


@pytest.mark.asyncio
async def test_bulk_edit_caps_batch_size(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        ids = [str(uuid.uuid4()) for _ in range(501)]
        r = await c.post(
            "/api/v1/work-items/bulk/edit", json={"ids": ids, "priority": "low"}
        )
        assert r.status_code == 422


@pytest.mark.asyncio
async def test_bulk_edit_labels_add_and_remove(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        ids = await _create_items(c, pid)

        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids, "labels_add": ["Backend", "urgent"]},
        )
        assert r.status_code == 200, r.text
        assert all(sorted(item["labels"]) == ["Backend", "urgent"] for item in r.json())

        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids, "labels_remove": ["URGENT"], "labels_add": ["hotfix"]},
        )
        assert r.status_code == 200, r.text
        assert all(sorted(item["labels"]) == ["Backend", "hotfix"] for item in r.json())


@pytest.mark.asyncio
async def test_bulk_edit_moves_items_into_sprint(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    sprint = Sprint(project_id=seed_project.id, name="Sprint A")
    db_session.add(sprint)
    await db_session.flush()

    async with await _client(app_client) as c:
        ids = await _create_items(c, pid)
        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids, "sprint_id": str(sprint.id)},
        )
        assert r.status_code == 200, r.text
        assert all(item["sprint"]["id"] == str(sprint.id) for item in r.json())

        rows = (
            (await db_session.execute(select(SprintItem))).scalars().all()
        )
        assert {str(row.work_item_id) for row in rows} == set(ids)

        # Re-running is idempotent (no duplicate memberships).
        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids, "sprint_id": str(sprint.id)},
        )
        assert r.status_code == 200
        rows = (await db_session.execute(select(SprintItem))).scalars().all()
        assert len(rows) == 2


@pytest.mark.asyncio
async def test_bulk_edit_sprint_move_conflicts_reject_whole_batch(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    active = Sprint(project_id=seed_project.id, name="Active Sprint", status="active")
    target = Sprint(project_id=seed_project.id, name="Target Sprint", status="planning")
    db_session.add_all([active, target])
    await db_session.flush()

    async with await _client(app_client) as c:
        ids = await _create_items(c, pid)
        db_session.add(SprintItem(sprint_id=active.id, work_item_id=uuid.UUID(ids[0])))
        await db_session.flush()

        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids, "sprint_id": str(target.id)},
        )
        assert r.status_code == 422
        errors = r.json()["detail"]["errors"]
        assert [e["id"] for e in errors] == [ids[0]]
        assert "进行中的迭代" in errors[0]["reason"]


@pytest.mark.asyncio
async def test_bulk_edit_links_component_idempotently(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    component = Component(project_id=seed_project.id, name="Auth Module")
    db_session.add(component)
    await db_session.flush()

    async with await _client(app_client) as c:
        ids = await _create_items(c, pid)
        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids, "component_id": str(component.id)},
        )
        assert r.status_code == 200, r.text

        rows = (
            (await db_session.execute(select(WorkItemComponent))).scalars().all()
        )
        assert {str(row.work_item_id) for row in rows} == set(ids)

        # Second pass is a no-op: revisions stay untouched.
        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids, "component_id": str(component.id)},
        )
        assert r.status_code == 200
        assert all(item["revision"] == 2 for item in r.json())


@pytest.mark.asyncio
async def test_bulk_edit_governed_status_with_other_fields(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        ids = await _create_items(c, pid)
        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids, "status": "needs_review", "priority": "high"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert all(item["status"] == "needs_review" for item in body)
        assert all(item["priority"] == "high" for item in body)

        # Invalid transition explains per item and stays atomic.
        r = await c.post(
            "/api/v1/work-items/bulk/edit",
            json={"ids": ids, "status": "in_progress"},
        )
        assert r.status_code == 422
        errors = r.json()["detail"]["errors"]
        assert len(errors) == 2
        assert all(e["code"] == "invalid_transition" for e in errors)


@pytest.mark.asyncio
async def test_bulk_edit_does_not_scale_queries_per_item(
    db_session, app_client, seed_project
):
    """Bulk edit pays per batch, not per item: no per-row access or refresh.

    One project-level access verdict and one reload cover the whole batch, so
    a 20-item edit issues about as many statements as a 2-item edit. The
    measured count for 20 items is 14; the bound of 25 leaves room for
    unrelated setup while still failing loudly if a per-item permission check
    or per-row refresh loop comes back (that would add roughly one statement
    per item).
    """
    from sqlalchemy import event

    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        ids = await _create_items(c, pid, count=20)

    counter = {"count": 0}

    def _count(*_args: object) -> None:
        counter["count"] += 1

    sync_engine = db_session.get_bind().engine
    event.listen(sync_engine, "before_cursor_execute", _count)
    try:
        async with await _client(app_client) as c:
            counter["count"] = 0
            r = await c.post(
                "/api/v1/work-items/bulk/edit",
                json={"ids": ids, "priority": "high", "owner_id": str(seed_project.owner_id)},
            )
    finally:
        event.remove(sync_engine, "before_cursor_execute", _count)

    assert r.status_code == 200, r.text
    assert len(r.json()) == 20
    assert counter["count"] <= 25, counter["count"]
