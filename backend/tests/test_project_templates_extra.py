"""Extra project-templates router tests: admin gates and update branches."""

import uuid

import httpx
import pytest

from app.models.user import UserRole


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_create_template_requires_admin(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        r = await c.post("/api/v1/project-templates/", json={"name": f"t-{uuid.uuid4().hex[:8]}"})
        assert r.status_code == 403
        assert r.json()["detail"] == "需要管理员权限"


@pytest.mark.asyncio
async def test_update_template_requires_admin(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        r = await c.put(f"/api/v1/project-templates/{uuid.uuid4()}", json={"name": "x"})
        assert r.status_code == 403
        assert r.json()["detail"] == "需要管理员权限"


@pytest.mark.asyncio
async def test_delete_template_requires_admin(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        r = await c.delete(f"/api/v1/project-templates/{uuid.uuid4()}")
        assert r.status_code == 403
        assert r.json()["detail"] == "需要管理员权限"


@pytest.mark.asyncio
async def test_update_template_config_branches(db_session, app_client, seed_user):
    seed_user.role = UserRole.admin.value
    name = f"tpl-{uuid.uuid4().hex[:8]}"
    async with _client(app_client) as c:
        r = await c.post(
            "/api/v1/project-templates/",
            json={"name": name, "template_type": "scrum"},
        )
        assert r.status_code == 201, r.text
        template_id = r.json()["id"]

        r = await c.put(
            f"/api/v1/project-templates/{template_id}",
            json={
                "template_type": "kanban",
                "icon": "rocket",
                "board_config": {"columns": 4},
                "issue_types_config": {"types": ["bug", "task"]},
            },
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["template_type"] == "kanban"
        assert data["icon"] == "rocket"
        assert data["board_config"] == {"columns": 4}
        assert data["issue_types_config"] == {"types": ["bug", "task"]}
