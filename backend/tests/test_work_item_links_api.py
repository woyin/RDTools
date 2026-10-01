"""JR-U01: work item links API (blocks / duplicates / relates_to)."""

import httpx
import pytest
import uuid

from app.models.project import Project
from app.models.team import MemberRole, ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemLink


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_link_crud_and_both_directions(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        a = (await c.post("/api/v1/work-items/", json={"title": "A", "project_id": pid})).json()
        b = (await c.post("/api/v1/work-items/", json={"title": "B", "project_id": pid})).json()

        r = await c.post(f"/api/v1/work-items/{a['id']}/links", json={
            "link_type": "blocks", "target_id": b["id"],
        })
        assert r.status_code == 201, r.text
        link = r.json()
        assert link["direction"] == "outgoing"
        assert link["source"]["key"] == a["key"]
        assert link["target"]["key"] == b["key"]
        assert link["link_type"] == "blocks"
        assert link["blocker_done"] is False

        # Both endpoints see the link, with opposite directions.
        la = (await c.get(f"/api/v1/work-items/{a['id']}/links")).json()
        lb = (await c.get(f"/api/v1/work-items/{b['id']}/links")).json()
        assert [entry["id"] for entry in la] == [link["id"]]
        assert [entry["id"] for entry in lb] == [link["id"]]
        assert lb[0]["direction"] == "incoming"

        # Exact duplicate → 409.
        r = await c.post(f"/api/v1/work-items/{a['id']}/links", json={
            "link_type": "blocks", "target_id": b["id"],
        })
        assert r.status_code == 409

        # Self link → 422.
        r = await c.post(f"/api/v1/work-items/{a['id']}/links", json={
            "link_type": "relates_to", "target_id": a["id"],
        })
        assert r.status_code == 422

        # Unknown target → 404.
        r = await c.post(f"/api/v1/work-items/{a['id']}/links", json={
            "link_type": "relates_to",
            "target_id": "00000000-0000-0000-0000-000000000000",
        })
        assert r.status_code == 404

        # Remove the link; second removal → 404.
        r = await c.delete(f"/api/v1/work-items/{a['id']}/links/{link['id']}")
        assert r.status_code == 204
        assert (await c.get(f"/api/v1/work-items/{a['id']}/links")).json() == []
        r = await c.delete(f"/api/v1/work-items/{a['id']}/links/{link['id']}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_link_on_unknown_item_is_404(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.get(
            "/api/v1/work-items/00000000-0000-0000-0000-000000000000/links"
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_blocking_links_normalize_direction_and_reject_cycles(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        a, b, c_item = [
            (await c.post("/api/v1/work-items/", json={"title": name, "project_id": pid})).json()
            for name in ("A", "B", "C")
        ]

        created = await c.post(
            f"/api/v1/work-items/{b['id']}/links",
            json={"link_type": "blocked_by", "target_id": a["id"]},
        )
        assert created.status_code == 201, created.text
        link = created.json()
        assert link["source_id"] == a["id"]
        assert link["target_id"] == b["id"]
        assert link["link_type"] == "blocks"
        assert link["direction"] == "incoming"

        duplicate_reverse = await c.post(
            f"/api/v1/work-items/{a['id']}/links",
            json={"link_type": "blocks", "target_id": b["id"]},
        )
        assert duplicate_reverse.status_code == 409

        second = await c.post(
            f"/api/v1/work-items/{b['id']}/links",
            json={"link_type": "blocks", "target_id": c_item["id"]},
        )
        assert second.status_code == 201, second.text
        cycle = await c.post(
            f"/api/v1/work-items/{c_item['id']}/links",
            json={"link_type": "blocks", "target_id": a["id"]},
        )
        assert cycle.status_code == 409


@pytest.mark.asyncio
async def test_link_writes_require_edit_on_both_items(db_session, app_client, seed_project, seed_user):
    from app.core.deps import get_current_user
    from app.main import app

    viewer = User(
        username=f"viewer-{uuid.uuid4().hex[:8]}",
        email=f"viewer-{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(viewer)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=seed_project.id, user_id=viewer.id, role=MemberRole.viewer.value))
    a = WorkItem(title="Visible source", project_id=seed_project.id, reporter_id=seed_user.id)
    b = WorkItem(title="Visible target", project_id=seed_project.id, reporter_id=seed_user.id)
    db_session.add_all([a, b])
    await db_session.flush()
    link = WorkItemLink(source_id=a.id, target_id=b.id, link_type="blocks")
    db_session.add(link)
    await db_session.flush()

    async def override_viewer():
        return viewer

    app.dependency_overrides[get_current_user] = override_viewer
    async with await _client(app_client) as c:
        created = await c.post(
            f"/api/v1/work-items/{a.id}/links",
            json={"link_type": "relates_to", "target_id": str(b.id)},
        )
        removed = await c.delete(f"/api/v1/work-items/{a.id}/links/{link.id}")
    assert created.status_code == 403
    assert removed.status_code == 403


@pytest.mark.asyncio
async def test_links_reject_cross_project_and_hide_invisible_endpoint_details(
    db_session, app_client, seed_project, seed_user
):
    other_owner = User(
        username=f"owner-{uuid.uuid4().hex[:8]}",
        email=f"owner-{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(other_owner)
    await db_session.flush()
    other_project = Project(
        name="Private project", key=f"X{uuid.uuid4().hex[:6].upper()}", owner_id=other_owner.id
    )
    db_session.add(other_project)
    await db_session.flush()
    a = WorkItem(title="Visible source", project_id=seed_project.id, reporter_id=seed_user.id)
    hidden = WorkItem(title="Secret work item", project_id=other_project.id, reporter_id=other_owner.id)
    db_session.add_all([a, hidden])
    await db_session.flush()
    historical_link = WorkItemLink(source_id=a.id, target_id=hidden.id, link_type="relates_to")
    db_session.add(historical_link)
    await db_session.flush()

    async with await _client(app_client) as c:
        cross_project = await c.post(
            f"/api/v1/work-items/{a.id}/links",
            json={"link_type": "blocks", "target_id": str(hidden.id)},
        )
        listed = await c.get(f"/api/v1/work-items/{a.id}/links")
    assert cross_project.status_code == 403  # invisible target is never disclosed
    assert listed.status_code == 200
    assert listed.json() == []
    assert "Secret work item" not in listed.text

    visible_project = Project(
        name="Another visible project",
        key=f"V{uuid.uuid4().hex[:6].upper()}",
        owner_id=seed_user.id,
    )
    db_session.add(visible_project)
    await db_session.flush()
    visible_target = WorkItem(
        title="Visible elsewhere", project_id=visible_project.id, reporter_id=seed_user.id
    )
    db_session.add(visible_target)
    await db_session.flush()
    async with await _client(app_client) as c:
        visible_cross_project = await c.post(
            f"/api/v1/work-items/{a.id}/links",
            json={"link_type": "blocks", "target_id": str(visible_target.id)},
        )
    assert visible_cross_project.status_code == 422
    assert visible_cross_project.json()["detail"] == "事项依赖仅支持同一项目内的事项"
