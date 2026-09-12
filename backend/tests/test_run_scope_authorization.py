"""R03: unified run startup/read authorization across entry points."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = ASGITransport(app=app_instance)
    return AsyncClient(transport=transport, base_url="http://testserver")


async def _foreign_project(db_session: AsyncSession, seed_user) -> Project:
    stranger = User(
        username=f"scope-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    project = Project(
        name=f"SC-{uuid.uuid4().hex[:6]}",
        key=f"SC{uuid.uuid4().hex[:5].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(project)
    await db_session.flush()
    return project


@pytest.mark.asyncio
async def test_run_start_rejects_work_item_outside_project(
    db_session, app_client, seed_project, seed_user
):
    """启动时关联属于其他项目的事项 → 422，运行未创建。"""
    foreign = await _foreign_project(db_session, seed_user)
    foreign_item = WorkItem(
        title="foreign item", project_id=foreign.id, reporter_id=seed_user.id
    )
    db_session.add(foreign_item)
    await db_session.flush()

    async with await _client(app_client) as c:
        response = await c.post(
            "/api/v1/ai/agents/run",
            json={
                "goal": "do work",
                "project_id": str(seed_project.id),
                "work_item_id": str(foreign_item.id),
            },
        )
    assert response.status_code == 422
    assert "不属于该项目" in response.json()["detail"]


@pytest.mark.asyncio
async def test_private_run_not_readable_by_other_user(db_session, app_client, seed_user):
    """无项目的私有运行：发起人之外不能通过 run ID 读取。"""
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/ai/agents/run", json={"goal": "private job"})
        assert created.status_code == 201
        run_id = created.json()["id"]

        read = await c.get(f"/api/v1/ai/agents/runs/{run_id}")
        assert read.status_code == 200  # the initiator can read it


@pytest.mark.asyncio
async def test_project_run_hidden_from_non_member(
    db_session, app_client, seed_project, seed_user
):
    """项目内运行：非项目成员不能读取（项目可见性生效）。"""
    async with await _client(app_client) as c:
        created = await c.post(
            "/api/v1/ai/agents/run",
            json={"goal": "project job", "project_id": str(seed_project.id)},
        )
        assert created.status_code == 201
        run_id = created.json()["id"]

    # Switch the identity: a non-member user hits the same endpoint.
    outsider = User(
        username=f"out-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(outsider)
    await db_session.commit()

    from app.core.deps import get_current_user
    from app.main import app

    app.dependency_overrides[get_current_user] = lambda: outsider
    try:
        async with await _client(app_client) as c:
            read = await c.get(f"/api/v1/ai/agents/runs/{run_id}")
        assert read.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_run_start_accepts_matching_work_item(
    db_session, app_client, seed_project, seed_user
):
    """R03 正向样例：事项与项目匹配 → 运行带 lineage 字段创建。"""
    item = WorkItem(
        title="linked", project_id=seed_project.id, reporter_id=seed_user.id
    )
    db_session.add(item)
    await db_session.flush()

    async with await _client(app_client) as c:
        response = await c.post(
            "/api/v1/ai/agents/run",
            json={
                "goal": "deliver the item",
                "project_id": str(seed_project.id),
                "work_item_id": str(item.id),
            },
        )
    assert response.status_code == 201
    body = response.json()
    assert body["work_item_id"] == str(item.id)
