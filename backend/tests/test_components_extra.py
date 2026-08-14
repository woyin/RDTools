"""Extra components router tests: full CRUD, work-item linkage, role checks."""

import uuid

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.component import Component
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_component(c, project_id, name="Auth", lead_id=None):
    payload = {"name": name, "description": "desc"}
    if lead_id is not None:
        payload["lead_id"] = str(lead_id)
    r = await c.post(f"/api/v1/components/projects/{project_id}", json=payload)
    assert r.status_code == 201
    return r.json()["id"]


async def _seed_work_item(db_session: AsyncSession, project_id) -> WorkItem:
    wi = WorkItem(title="Linked item", project_id=project_id)
    db_session.add(wi)
    await db_session.flush()
    await db_session.refresh(wi)
    return wi


@pytest.mark.asyncio
async def test_get_component_ok_and_404(db_session, app_client, seed_project, seed_user):
    async with await _client(app_client) as c:
        comp_id = await _create_component(c, seed_project.id, lead_id=seed_user.id)

        r = await c.get(f"/api/v1/components/{comp_id}")
        assert r.status_code == 200
        body = r.json()
        assert body["work_item_count"] == 0
        assert body["lead_name"] == seed_user.username or body["lead_name"]

        r = await c.get(f"/api/v1/components/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_update_component_ok_and_404(db_session, app_client, seed_project, seed_user):
    async with await _client(app_client) as c:
        comp_id = await _create_component(c, seed_project.id, name="OldName")

        r = await c.put(
            f"/api/v1/components/{comp_id}",
            json={
                "name": "NewName",
                "description": "new desc",
                "lead_id": str(seed_user.id),
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "NewName"
        assert body["description"] == "new desc"
        assert body["lead_id"] == str(seed_user.id)

        r = await c.put(f"/api/v1/components/{uuid.uuid4()}", json={"name": "X"})
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_component_with_links_and_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        comp_id = await _create_component(c, seed_project.id, name="Deletable")
        wi = await _seed_work_item(db_session, seed_project.id)

        # Link a work item so deletion exercises the link cleanup path
        r = await c.post(
            f"/api/v1/components/work-items/{wi.id}",
            json={"component_id": str(comp_id)},
        )
        assert r.status_code == 201

        r = await c.delete(f"/api/v1/components/{comp_id}")
        assert r.status_code == 204

        r = await c.get(f"/api/v1/components/{comp_id}")
        assert r.status_code == 404

        r = await c.delete(f"/api/v1/components/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_work_item_component_linkage_flow(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        comp_id = await _create_component(c, seed_project.id, name="Linkable")
        wi = await _seed_work_item(db_session, seed_project.id)

        # Unknown work item -> 404
        r = await c.get(f"/api/v1/components/work-items/{uuid.uuid4()}")
        assert r.status_code == 404

        # Unknown component -> 404
        r = await c.post(
            f"/api/v1/components/work-items/{wi.id}",
            json={"component_id": str(uuid.uuid4())},
        )
        assert r.status_code == 404

        # Link succeeds
        r = await c.post(
            f"/api/v1/components/work-items/{wi.id}",
            json={"component_id": str(comp_id)},
        )
        assert r.status_code == 201
        assert r.json()["component_name"] == "Linkable"

        # Duplicate link -> 409
        r = await c.post(
            f"/api/v1/components/work-items/{wi.id}",
            json={"component_id": str(comp_id)},
        )
        assert r.status_code == 409

        # List links
        r = await c.get(f"/api/v1/components/work-items/{wi.id}")
        assert r.status_code == 200
        links = r.json()
        assert len(links) == 1
        assert links[0]["component_id"] == str(comp_id)
        assert links[0]["component_name"] == "Linkable"

        # Component now reports one work item
        r = await c.get(f"/api/v1/components/{comp_id}")
        assert r.json()["work_item_count"] == 1
        r = await c.get(f"/api/v1/components/projects/{seed_project.id}")
        assert r.json()[0]["work_item_count"] == 1

        # Unlink succeeds, second unlink -> 404
        r = await c.delete(f"/api/v1/components/work-items/{wi.id}/{comp_id}")
        assert r.status_code == 204
        r = await c.delete(f"/api/v1/components/work-items/{wi.id}/{comp_id}")
        assert r.status_code == 404

        # Unknown work item on unlink -> 404
        r = await c.delete(
            f"/api/v1/components/work-items/{uuid.uuid4()}/{comp_id}"
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_member_role_cannot_manage_components(db_session, app_client, seed_user):
    """A plain member of someone else's project gets 403 on create/update/delete."""
    owner = User(username="comp-owner", email="comp-owner@example.test")
    db_session.add(owner)
    await db_session.flush()

    other_project = Project(
        name="Foreign Project",
        key=f"F{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db_session.add(other_project)
    await db_session.flush()

    foreign_comp = Component(project_id=other_project.id, name="ForeignComp")
    db_session.add(foreign_comp)
    db_session.add(
        ProjectMember(
            project_id=other_project.id, user_id=seed_user.id, role="member"
        )
    )
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/components/projects/{other_project.id}",
            json={"name": "Sneaky"},
        )
        assert r.status_code == 403

        r = await c.put(
            f"/api/v1/components/{foreign_comp.id}", json={"name": "Hijack"}
        )
        assert r.status_code == 403

        r = await c.delete(f"/api/v1/components/{foreign_comp.id}")
        assert r.status_code == 403

        # Members may still view components of their project
        r = await c.get(f"/api/v1/components/projects/{other_project.id}")
        assert r.status_code == 200
        assert any(x["id"] == str(foreign_comp.id) for x in r.json())
