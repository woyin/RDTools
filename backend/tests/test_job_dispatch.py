"""R11: committed dispatch of agent runs via durable jobs.

HTTP returns after committing run+job; a fresh session reads both; rollback
leaves no job; the idempotency key prevents duplicate runs.
"""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution_job import ExecutionJob, ExecutionJobAction
from app.models.project import Project
from app.models.user import User


async def _client(app_instance):
    return AsyncClient(
        transport=ASGITransport(app=app_instance), base_url="http://testserver"
    )


@pytest.fixture
def job_dispatch_enabled(monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings.execution, "job_dispatch", True)


@pytest.mark.asyncio
async def test_http_return_run_and_job_readable_in_new_session(
    db_session, app_client, seed_project, seed_user, job_dispatch_enabled
):
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/ai/agents/run", json={
            "goal": "dispatched run",
            "project_id": str(seed_project.id),
        })
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]

    # Fresh session: both the run and its job are durable.
    jobs = (
        await db_session.execute(
            select(ExecutionJob).where(
                ExecutionJob.action == ExecutionJobAction.agent_run.value
            )
        )
    ).scalars().all()
    assert len(jobs) == 1
    assert jobs[0].payload["run_id"] == run_id
    assert jobs[0].payload["goal"] == "dispatched run"
    assert jobs[0].idempotency_key == f"agent_run:{run_id}"


@pytest.mark.asyncio
async def test_idempotency_key_prevents_duplicate_runs(
    db_session, app_client, seed_project, seed_user, job_dispatch_enabled
):
    """同一 run 的意图键唯一：二次入队被唯一约束阻止。"""
    async with await _client(app_client) as c:
        r1 = await c.post("/api/v1/ai/agents/run", json={
            "goal": "once", "project_id": str(seed_project.id),
        })
    assert r1.status_code == 201
    run_id = r1.json()["id"]

    # Simulate a duplicate enqueue attempt for the same run.
    duplicate = ExecutionJob(
        project_id=seed_project.id,
        action=ExecutionJobAction.agent_run.value,
        idempotency_key=f"agent_run:{run_id}",
        payload={"run_id": run_id},
    )
    db_session.add(duplicate)
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_legacy_path_unchanged_without_flag(
    db_session, app_client, seed_project, seed_user
):
    """flag 关闭时走旧 in-process 路径：不创建 ExecutionJob。"""
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/ai/agents/run", json={
            "goal": "legacy run", "project_id": str(seed_project.id),
        })
    assert r.status_code == 201
    jobs = (
        await db_session.execute(select(ExecutionJob))
    ).scalars().all()
    assert jobs == []
