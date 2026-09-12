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


# --- A27: defect back-link dedupe and origin tracing --------------------------


@pytest.mark.asyncio
async def test_repeated_failures_reuse_one_open_defect(db_session, app_client, seed_user, seed_project):
    """同一用例重复失败：不生成不可识别的重复缺陷。"""
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/test-runs/", json={
            "project_id": str(seed_project.id),
            "name": "回归 R1",
        })
        assert created.status_code == 201, created.text
        run_id = created.json()["id"]

        first = await c.post(f"/api/v1/test-runs/{run_id}/results", json={
            "status": "failed",
            "actual_result": "接口 500",
            "create_bug_on_failure": True,
        })
        assert first.status_code in (200, 201), first.text
        bug_1 = first.json()["bug_work_item_id"]
        assert bug_1

        second = await c.post(f"/api/v1/test-runs/{run_id}/results", json={
            "status": "failed",
            "actual_result": "接口仍然 500",
            "create_bug_on_failure": True,
        })
        bug_2 = second.json()["bug_work_item_id"]
        assert bug_2 == bug_1  # linked to the SAME open defect

        from sqlalchemy import select

        from app.models.work_item import WorkItem

        defects = (
            await db_session.execute(
                select(WorkItem).where(
                    WorkItem.source_summary.like(f"test_run:{run_id}:%")
                )
            )
        ).scalars().all()
        assert len(defects) == 1


@pytest.mark.asyncio
async def test_defect_back_link_resolves_to_source_run(db_session, app_client, seed_user, seed_project):
    """缺陷 → 来源执行的反向查询；非缺陷事项返回 404。"""
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/test-runs/", json={
            "project_id": str(seed_project.id),
            "name": "回归 R2",
        })
        run_id = created.json()["id"]
        failed = await c.post(f"/api/v1/test-runs/{run_id}/results", json={
            "status": "failed",
            "create_bug_on_failure": True,
        })
        bug_id = failed.json()["bug_work_item_id"]

        origin = await c.get(f"/api/v1/test-runs/by-defect/{bug_id}")
        assert origin.status_code == 200
        assert origin.json()["run_id"] == run_id
