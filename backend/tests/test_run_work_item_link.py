"""Coding agent runs must link to work items within the same project."""
import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.coding_agent_run import CodingAgentRun
from app.models.project import Project
from app.models.repository import Repository
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_start_run_rejects_unknown_work_item(db_session, app_client, seed_project):
    repo = Repository(
        project_id=seed_project.id,
        name="r",
        url="https://example.test/r.git",
    )
    db_session.add(repo)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/projects/{seed_project.id}/coding-agent-runs",
            json={"prompt": "p", "work_item_id": str(uuid.uuid4())},
        )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_start_run_rejects_cross_project_work_item(
    db_session, app_client, seed_project, seed_user
):
    other = Project(
        name="Other", key=f"P{uuid.uuid4().hex[:6].upper()}", owner_id=seed_user.id
    )
    db_session.add(other)
    await db_session.flush()
    db_session.add(
        Repository(project_id=seed_project.id, name="r", url="https://example.test/r.git")
    )
    foreign_item = WorkItem(title="Foreign", project_id=other.id)
    db_session.add(foreign_item)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/projects/{seed_project.id}/coding-agent-runs",
            json={"prompt": "p", "work_item_id": str(foreign_item.id)},
        )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_list_runs_by_work_item(db_session, app_client, seed_project, seed_user):
    work_item = WorkItem(title="Linked", project_id=seed_project.id)
    db_session.add(work_item)
    await db_session.flush()
    db_session.add(
        CodingAgentRun(
            project_id=seed_project.id,
            user_id=seed_user.id,
            agent_name="claude-code",
            prompt="p",
            workspace_path="/tmp/ws",
            work_item_id=work_item.id,
        )
    )
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/work-items/{work_item.id}/coding-agent-runs")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1
    assert body[0]["work_item_id"] == str(work_item.id)
    assert body[0]["agent_name"] == "claude-code"


@pytest.mark.asyncio
async def test_list_runs_unknown_work_item_404(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/work-items/{uuid.uuid4()}/coding-agent-runs")
    assert r.status_code == 404
