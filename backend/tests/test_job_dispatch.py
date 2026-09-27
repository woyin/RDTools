"""R11: committed dispatch of agent runs via durable jobs.

HTTP returns after committing run+job; a fresh session reads both; rollback
leaves no job; the idempotency key prevents duplicate runs.
"""


import asyncio

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.execution_job import ExecutionJob, ExecutionJobAction
from app.models.agent_run import AgentRun
from app.ai.agents.service import AgentService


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
async def test_failed_job_insert_leaves_no_committed_run(db_session, seed_project, seed_user, job_dispatch_enabled):
    await db_session.commit()
    # Real database failure at the insert boundary, after the run was flushed.
    await db_session.execute(text("CREATE TRIGGER fail_job_insert BEFORE INSERT ON execution_jobs BEGIN SELECT RAISE(ABORT, 'injected job failure'); END"))
    await db_session.commit()
    with pytest.raises(IntegrityError, match="injected job failure"):
        await AgentService(db_session).start_run_background(user=seed_user, project_id=seed_project.id, goal="must be atomic")
    await db_session.rollback()
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)
    async with sessions() as reader:
        assert await reader.scalar(select(func.count()).select_from(AgentRun)) == 0
        assert await reader.scalar(select(func.count()).select_from(ExecutionJob)) == 0


@pytest.mark.asyncio
async def test_same_operation_returns_same_run_and_rejects_changed_input(db_session, app_client, seed_project, job_dispatch_enabled):
    request = {"goal": "  deliver one change  ", "project_id": str(seed_project.id), "operation_id": "submit-one"}
    async with await _client(app_client) as client:
        first = await client.post("/api/v1/ai/agents/run", json=request)
        same = await client.post("/api/v1/ai/agents/run", json={**request, "goal": "deliver one change"})
        changed = await client.post("/api/v1/ai/agents/run", json={**request, "goal": "another change"})
    assert first.status_code == same.status_code == 201
    assert first.json()["id"] == same.json()["id"]
    assert changed.status_code == 409
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)
    async with sessions() as reader:
        runs = (await reader.scalars(select(AgentRun))).all()
        jobs = (await reader.scalars(select(ExecutionJob))).all()
        assert len(runs) == len(jobs) == 1
        assert jobs[0].agent_run_id == runs[0].id
        assert jobs[0].id != runs[0].id


@pytest.mark.asyncio
async def test_explicit_durable_request_requires_a_project_without_creating_a_run(db_session, app_client, job_dispatch_enabled):
    async with AsyncClient(transport=ASGITransport(app=app_client, raise_app_exceptions=False), base_url="http://test") as client:
        response = await client.post("/api/v1/ai/agents/run", json={"goal": "managed work", "execution_mode": "durable"})
    assert response.status_code == 422
    assert await db_session.scalar(select(func.count()).select_from(AgentRun)) == 0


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
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)
    async with sessions() as reader:
        jobs = (
            await reader.execute(
                select(ExecutionJob).where(
                    ExecutionJob.action == ExecutionJobAction.agent_run.value
                )
            )
        ).scalars().all()
        persisted_run = await reader.get(AgentRun, jobs[0].agent_run_id)
        assert persisted_run is not None
        assert persisted_run.execution_mode == "durable"
    assert len(jobs) == 1
    assert jobs[0].payload["run_id"] == run_id
    assert jobs[0].payload["goal"] == "dispatched run"
    assert jobs[0].idempotency_key == f"agent_run:{run_id}"
    assert r.json()["execution_mode"] == "durable"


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
@pytest.mark.parametrize("exploration", [False, True])
async def test_legacy_path_remains_explicit_and_does_not_enqueue(
    legacy_database, monkeypatch, exploration
):
    """配置关闭或无项目探索时走 legacy；使用真实测试 DB 和离线 Provider。"""
    from app.core.config import get_settings
    app_client, sessions, project_id = legacy_database
    monkeypatch.setattr(get_settings().execution, "job_dispatch", exploration)
    monkeypatch.setattr(get_settings().ai, "stub_responses", True)
    monkeypatch.setattr("app.core.database.async_session", sessions)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/ai/agents/run", json={
            "goal": "legacy run", "project_id": None if exploration else str(project_id),
        })
    assert r.status_code == 201
    assert r.json()["execution_mode"] == "legacy"
    # Observe terminal state before fixture shutdown, so the actual background
    # database session has time to commit and close.
    async with asyncio.timeout(5):
        while True:
            async with await _client(app_client) as client:
                state = await client.get(f'/api/v1/ai/agents/runs/{r.json()["id"]}')
            assert state.status_code == 200, state.text
            if state.json()["status"] != "running":
                break
            await asyncio.sleep(0.01)
    async with sessions() as reader:
        assert await reader.scalar(select(func.count()).select_from(ExecutionJob)) == 0


@pytest_asyncio.fixture
async def legacy_database(tmp_path):
    """Background writes and HTTP polls must own independent connections.

    In-memory SQLite's StaticPool shares one connection: closing a polling
    session can roll back the background writer's uncommitted changes.
    """
    from app.core.database import Base, get_db
    from app.core.deps import get_current_user
    from app.main import app
    from app.models.project import Project
    from app.models.user import User

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'legacy.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        user = User(username="legacy", email="legacy@example.test")
        db.add(user)
        await db.flush()
        project = Project(name="legacy", key="LEGACY", owner_id=user.id)
        db.add(project)
        await db.commit()

    async def request_session():
        async with sessions() as db:
            yield db
            await db.commit()

    async def current_user():
        return user

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = request_session
    app.dependency_overrides[get_current_user] = current_user
    try:
        yield app, sessions, project.id
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
        await engine.dispose()
