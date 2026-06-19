"""Tests for Project Templates API."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.project_template import ProjectTemplate


@pytest_asyncio.fixture
async def admin_user(db_session):
    """Admin user for template management."""
    from app.models.user import User, UserRole
    user = User(
        username=f'admin-{uuid.uuid4().hex[:8]}',
        email=f'admin-{uuid.uuid4().hex[:8]}@example.test',
        role=UserRole.admin.value,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
def admin_app_client(db_session, admin_user):
    """App client with admin user for template management."""
    from app.core.database import get_db
    from app.core.deps import get_current_user

    async def override_db():
        yield db_session

    async def override_user():
        return admin_user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    try:
        yield app
    finally:
        app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def client(admin_app_client):
    transport = ASGITransport(app=admin_app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def seed_template(db_session):
    tmpl = ProjectTemplate(
        name="Scrum Template",
        description="Standard Scrum project setup",
        template_type="scrum",
        icon="rocket",
        is_system=True,
        is_active=True,
    )
    db_session.add(tmpl)
    await db_session.flush()
    await db_session.refresh(tmpl)
    return tmpl


@pytest_asyncio.fixture
async def seed_custom_template(db_session):
    tmpl = ProjectTemplate(
        name="My Custom Template",
        description="Custom template",
        template_type="custom",
        is_system=False,
        is_active=True,
    )
    db_session.add(tmpl)
    await db_session.flush()
    await db_session.refresh(tmpl)
    return tmpl


@pytest.mark.asyncio
class TestProjectTemplateCRUD:
    async def test_list_templates(self, client, seed_template):
        res = await client.get("/api/v1/project-templates")
        assert res.status_code == 200
        data = res.json()
        assert len(data) >= 1
        assert any(t["name"] == "Scrum Template" for t in data)

    async def test_list_templates_active_only(self, client, db_session, seed_template):
        inactive = ProjectTemplate(name="Inactive", template_type="simple", is_active=False)
        db_session.add(inactive)
        await db_session.flush()

        res = await client.get("/api/v1/project-templates", params={"active_only": True})
        names = [t["name"] for t in res.json()]
        assert "Inactive" not in names

    async def test_list_templates_all(self, client, db_session, seed_template):
        inactive = ProjectTemplate(name="Inactive All", template_type="simple", is_active=False)
        db_session.add(inactive)
        await db_session.flush()

        res = await client.get("/api/v1/project-templates", params={"active_only": False})
        names = [t["name"] for t in res.json()]
        assert "Inactive All" in names

    async def test_create_template(self, client):
        res = await client.post("/api/v1/project-templates", json={
            "name": "Kanban Board",
            "description": "Simple Kanban setup",
            "template_type": "kanban",
            "icon": "layout",
            "board_config": {"columns": ["To Do", "In Progress", "Done"], "wip_limits": {"In Progress": 3}},
        })
        assert res.status_code == 201
        data = res.json()
        assert data["name"] == "Kanban Board"
        assert data["template_type"] == "kanban"
        assert data["board_config"]["columns"] == ["To Do", "In Progress", "Done"]

    async def test_create_template_minimal(self, client):
        res = await client.post("/api/v1/project-templates", json={
            "name": "Simple Template",
        })
        assert res.status_code == 201
        assert res.json()["template_type"] == "simple"
        assert res.json()["is_system"] is False

    async def test_get_template(self, client, seed_template):
        res = await client.get(f"/api/v1/project-templates/{seed_template.id}")
        assert res.status_code == 200
        assert res.json()["name"] == "Scrum Template"
        assert res.json()["is_system"] is True

    async def test_get_template_not_found(self, client):
        fake_id = str(uuid.uuid4())
        res = await client.get(f"/api/v1/project-templates/{fake_id}")
        assert res.status_code == 404

    async def test_update_template(self, client, seed_custom_template):
        res = await client.put(
            f"/api/v1/project-templates/{seed_custom_template.id}",
            json={"name": "Renamed Template", "description": "Updated"},
        )
        assert res.status_code == 200
        assert res.json()["name"] == "Renamed Template"
        assert res.json()["description"] == "Updated"

    async def test_update_template_partial(self, client, seed_custom_template):
        res = await client.put(
            f"/api/v1/project-templates/{seed_custom_template.id}",
            json={"is_active": False},
        )
        assert res.status_code == 200
        assert res.json()["is_active"] is False
        assert res.json()["name"] == "My Custom Template"  # unchanged

    async def test_update_template_with_configs(self, client, seed_custom_template):
        res = await client.put(
            f"/api/v1/project-templates/{seed_custom_template.id}",
            json={
                "workflow_config": {"transitions": [{"from": "open", "to": "done"}]},
                "custom_fields_config": {"fields": [{"name": "Story Points", "type": "number"}]},
            },
        )
        assert res.status_code == 200
        assert res.json()["workflow_config"]["transitions"][0]["from"] == "open"

    async def test_delete_custom_template(self, client, seed_custom_template):
        res = await client.delete(f"/api/v1/project-templates/{seed_custom_template.id}")
        assert res.status_code == 204

    async def test_delete_system_template_rejected(self, client, seed_template):
        res = await client.delete(f"/api/v1/project-templates/{seed_template.id}")
        assert res.status_code == 403

    async def test_delete_nonexistent_template(self, client):
        fake_id = str(uuid.uuid4())
        res = await client.delete(f"/api/v1/project-templates/{fake_id}")
        assert res.status_code == 404

    async def test_update_nonexistent_template(self, client):
        fake_id = str(uuid.uuid4())
        res = await client.put(f"/api/v1/project-templates/{fake_id}", json={"name": "X"})
        assert res.status_code == 404

    async def test_system_templates_sorted_first(self, client, db_session, seed_custom_template):
        system = ProjectTemplate(name="AAA System", template_type="simple", is_system=True, is_active=True)
        db_session.add(system)
        await db_session.flush()

        res = await client.get("/api/v1/project-templates")
        data = res.json()
        # System templates should come first
        first_system_idx = next(i for i, t in enumerate(data) if t["is_system"])
        first_custom_idx = next((i for i, t in enumerate(data) if not t["is_system"]), len(data))
        assert first_system_idx < first_custom_idx or first_custom_idx == len(data)
