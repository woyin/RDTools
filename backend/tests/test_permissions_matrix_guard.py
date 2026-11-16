"""Permission matrix guards: reads must be authorised and side-effect free.

Before the fix any logged-in user could read any project's matrix, the read
inserted 432 default rows, and PUT /permissions/{id} with an unknown id
answered 500 instead of 404.
"""

import uuid

import httpx
import pytest
from sqlalchemy import func, select

from app.core.deps import get_current_user
from app.models.permission import RolePermission
from app.models.team import ProjectMember
from app.models.user import User


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _client_as(app_instance, user: User):
    async def override_user():
        return user

    app_instance.dependency_overrides[get_current_user] = override_user
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _member(db_session, project) -> User:
    user = User(
        username=f"member-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=project.id, user_id=user.id, role="member"))
    await db_session.flush()
    return user


async def _row_count(db_session) -> int:
    return (
        await db_session.execute(select(func.count()).select_from(RolePermission))
    ).scalar_one()


@pytest.mark.asyncio
async def test_matrix_requires_settings_administer(db_session, app_client, seed_project):
    member = await _member(db_session, seed_project)
    async with await _client_as(app_client, member) as c:
        response = await c.get(f"/api/v1/permissions/matrix?project_id={seed_project.id}")
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "当前角色没有执行该操作的权限"


@pytest.mark.asyncio
async def test_global_matrix_requires_a_global_admin(db_session, app_client, seed_project):
    member = await _member(db_session, seed_project)
    async with await _client_as(app_client, member) as c:
        denied = await c.get("/api/v1/permissions/matrix")
    assert denied.status_code == 403, denied.text
    assert denied.json()["detail"] == "仅管理员可查看全局权限矩阵"


@pytest.mark.asyncio
async def test_reading_the_matrix_does_not_materialise_rows(
    db_session, app_client, seed_project
):
    async with await _client(app_client) as c:
        response = await c.get(f"/api/v1/permissions/matrix?project_id={seed_project.id}")
        assert response.status_code == 200
        body = response.json()
        assert len(body["permissions"]) == 4 * 18 * 6
    assert await _row_count(db_session) == 0


@pytest.mark.asyncio
async def test_synthesised_cells_are_deterministic_and_follow_the_default_table(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        first = (await c.get(f"/api/v1/permissions/matrix?project_id={pid}")).json()
        second = (await c.get(f"/api/v1/permissions/matrix?project_id={pid}")).json()
    assert [cell["id"] for cell in first["permissions"]] == [
        cell["id"] for cell in second["permissions"]
    ]
    by_key = {
        (cell["role"], cell["resource"], cell["action"]): cell
        for cell in first["permissions"]
    }
    viewer_settings = by_key[("viewer", "settings", "view")]
    assert viewer_settings["allowed"] is False
    assert viewer_settings["id"] == str(
        uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"rdtools-permission:{pid}:viewer:settings:view",
        )
    )
    assert viewer_settings["created_at"] == "1970-01-01T00:00:00"
    assert by_key[("owner", "settings", "administer")]["allowed"] is True


@pytest.mark.asyncio
async def test_stored_overrides_win_over_synthesised_defaults(
    db_session, app_client, seed_project
):
    async with await _client(app_client) as c:
        created = await c.post(
            "/api/v1/permissions/",
            json={
                "project_id": str(seed_project.id),
                "role": "viewer",
                "resource": "work_items",
                "action": "create",
                "allowed": True,
            },
        )
        assert created.status_code == 200, created.text
        matrix = (
            await c.get(f"/api/v1/permissions/matrix?project_id={seed_project.id}")
        ).json()
    cells = [
        p
        for p in matrix["permissions"]
        if (p["role"], p["resource"], p["action"]) == ("viewer", "work_items", "create")
    ]
    assert len(cells) == 1
    assert cells[0]["allowed"] is True
    assert cells[0]["id"] == created.json()["id"]


@pytest.mark.asyncio
async def test_update_permission_with_unknown_id_answers_404(
    db_session, app_client, seed_project
):
    async with await _client(app_client) as c:
        response = await c.put(f"/api/v1/permissions/{uuid.uuid4()}", json={"allowed": True})
    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "权限记录不存在"
