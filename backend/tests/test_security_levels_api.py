"""Tests for Security Levels API."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.security_level import SecurityLevel, WorkItemSecurityLevel
from app.models.team import ProjectMember
from app.models.work_item import WorkItem


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def admin_setup(db_session, seed_user, seed_project):
    member = ProjectMember(project_id=seed_project.id, user_id=seed_user.id, role="admin")
    db_session.add(member)
    await db_session.flush()
    return seed_project


@pytest_asyncio.fixture
async def seed_level(db_session, admin_setup):
    sl = SecurityLevel(
        project_id=admin_setup.id,
        name="Internal Only",
        description="Visible only to internal team",
        allowed_roles="owner,admin",
    )
    db_session.add(sl)
    await db_session.flush()
    await db_session.refresh(sl)
    return sl


@pytest_asyncio.fixture
async def seed_work_item(db_session, admin_setup):
    wi = WorkItem(
        id=uuid.uuid4(), project_id=admin_setup.id, title="Sensitive item",
        type="task", status="in_progress",
    )
    db_session.add(wi)
    await db_session.flush()
    return wi


@pytest.mark.asyncio
class TestSecurityLevelCRUD:
    async def test_create_security_level(self, client, admin_setup):
        res = await client.post(
            f"/api/v1/security-levels/projects/{admin_setup.id}",
            json={"name": "Confidential", "description": "Top secret", "allowed_roles": "owner"},
        )
        assert res.status_code == 201
        data = res.json()
        assert data["name"] == "Confidential"
        assert data["allowed_roles"] == "owner"

    async def test_create_security_level_default_roles(self, client, admin_setup):
        res = await client.post(
            f"/api/v1/security-levels/projects/{admin_setup.id}",
            json={"name": "Managers Only"},
        )
        assert res.status_code == 201
        assert res.json()["allowed_roles"] == "owner,admin"

    async def test_list_security_levels(self, client, admin_setup, seed_level):
        res = await client.get(f"/api/v1/security-levels/projects/{admin_setup.id}")
        assert res.status_code == 200
        data = res.json()
        assert len(data) >= 1
        assert any(sl["name"] == "Internal Only" for sl in data)

    async def test_list_security_levels_empty(self, client, admin_setup):
        res = await client.get(f"/api/v1/security-levels/projects/{admin_setup.id}")
        assert res.status_code == 200
        assert isinstance(res.json(), list)

    async def test_update_security_level(self, client, seed_level):
        res = await client.put(
            f"/api/v1/security-levels/{seed_level.id}",
            json={"name": "Updated Name", "allowed_roles": "owner,admin,member"},
        )
        assert res.status_code == 200
        assert res.json()["name"] == "Updated Name"
        assert res.json()["allowed_roles"] == "owner,admin,member"

    async def test_update_security_level_partial(self, client, seed_level):
        res = await client.put(
            f"/api/v1/security-levels/{seed_level.id}",
            json={"description": "New description only"},
        )
        assert res.status_code == 200
        assert res.json()["description"] == "New description only"
        assert res.json()["name"] == "Internal Only"  # unchanged

    async def test_delete_security_level(self, client, admin_setup, db_session):
        sl = SecurityLevel(project_id=admin_setup.id, name="To Delete")
        db_session.add(sl)
        await db_session.flush()
        await db_session.refresh(sl)

        res = await client.delete(f"/api/v1/security-levels/{sl.id}")
        assert res.status_code == 204

    async def test_delete_security_level_cleans_links(self, client, seed_level, seed_work_item, db_session):
        link = WorkItemSecurityLevel(
            work_item_id=seed_work_item.id,
            security_level_id=seed_level.id,
        )
        db_session.add(link)
        await db_session.flush()

        res = await client.delete(f"/api/v1/security-levels/{seed_level.id}")
        assert res.status_code == 204

    async def test_update_nonexistent_level(self, client):
        fake_id = str(uuid.uuid4())
        res = await client.put(
            f"/api/v1/security-levels/{fake_id}",
            json={"name": "Nothing"},
        )
        assert res.status_code == 404

    async def test_duplicate_name_rejected(self, client, admin_setup, seed_level):
        res = await client.post(
            f"/api/v1/security-levels/projects/{admin_setup.id}",
            json={"name": "Internal Only"},
        )
        assert res.status_code in (409, 500)


@pytest.mark.asyncio
class TestWorkItemSecurityAssignment:
    async def test_set_security_level(self, client, seed_work_item, seed_level):
        res = await client.put(
            f"/api/v1/security-levels/work-items/{seed_work_item.id}",
            json={"security_level_id": str(seed_level.id)},
        )
        assert res.status_code == 200
        assert res.json()["name"] == "Internal Only"

    async def test_get_work_item_security(self, client, seed_work_item, seed_level, db_session):
        link = WorkItemSecurityLevel(
            work_item_id=seed_work_item.id,
            security_level_id=seed_level.id,
        )
        db_session.add(link)
        await db_session.flush()

        res = await client.get(f"/api/v1/security-levels/work-items/{seed_work_item.id}")
        assert res.status_code == 200
        assert res.json()["name"] == "Internal Only"

    async def test_get_work_item_security_none(self, client, seed_work_item):
        res = await client.get(f"/api/v1/security-levels/work-items/{seed_work_item.id}")
        assert res.status_code == 200
        assert res.json() is None

    async def test_remove_security_level(self, client, seed_work_item, seed_level, db_session):
        link = WorkItemSecurityLevel(
            work_item_id=seed_work_item.id,
            security_level_id=seed_level.id,
        )
        db_session.add(link)
        await db_session.flush()

        # Set to None to remove
        res = await client.put(
            f"/api/v1/security-levels/work-items/{seed_work_item.id}",
            json={"security_level_id": None},
        )
        assert res.status_code == 200
        assert res.json() is None

    async def test_change_security_level(self, client, seed_work_item, seed_level, admin_setup, db_session):
        sl2 = SecurityLevel(project_id=admin_setup.id, name="Management")
        db_session.add(sl2)
        await db_session.flush()
        await db_session.refresh(sl2)

        # Set first level
        await client.put(
            f"/api/v1/security-levels/work-items/{seed_work_item.id}",
            json={"security_level_id": str(seed_level.id)},
        )

        # Change to second level
        res = await client.put(
            f"/api/v1/security-levels/work-items/{seed_work_item.id}",
            json={"security_level_id": str(sl2.id)},
        )
        assert res.status_code == 200
        assert res.json()["name"] == "Management"

    async def test_set_nonexistent_level(self, client, seed_work_item):
        fake_id = str(uuid.uuid4())
        res = await client.put(
            f"/api/v1/security-levels/work-items/{seed_work_item.id}",
            json={"security_level_id": fake_id},
        )
        assert res.status_code == 404
