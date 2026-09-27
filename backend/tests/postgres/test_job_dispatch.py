"""Atomic dispatch and idempotency through independent database sessions."""

import asyncio
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.ai.agents.service import AgentService
from app.core.config import get_settings
from app.models.agent_run import AgentRun
from app.models.execution_job import ExecutionJob
from app.models.project import Project
from app.models.user import User


async def seed(db):
    user = User(username=f"dispatch-{uuid.uuid4().hex[:8]}", email=f"{uuid.uuid4().hex}@example.test")
    db.add(user)
    await db.flush()
    project = Project(name="dispatch", key=f"D{uuid.uuid4().hex[:8]}", owner_id=user.id)
    db.add(project)
    await db.commit()
    return user.id, project.id


@pytest.mark.asyncio
@pytest.mark.parametrize("different_input", [False, True])
async def test_concurrent_requests_create_one_run_and_one_job(pg_session, pg_session_factory, monkeypatch, different_input):
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    user_id, project_id = await seed(pg_session)
    barrier = asyncio.Barrier(2)

    async def request(goal):
        async with pg_session_factory() as db:
            user = await db.get(User, user_id)
            await barrier.wait()
            try:
                run = await AgentService(db).start_run_background(
                    user=user, project_id=project_id, goal=goal, operation_id="one-operation"
                )
                return run.id
            except HTTPException as exc:
                return exc.status_code

    results = await asyncio.gather(request("same input"), request("changed" if different_input else "same input"))
    if different_input:
        assert sum(result == 409 for result in results) == 1
    else:
        assert results[0] == results[1]
    async with pg_session_factory() as reader:
        runs = (await reader.scalars(select(AgentRun))).all()
        jobs = (await reader.scalars(select(ExecutionJob))).all()
        assert len(runs) == len(jobs) == 1
        assert jobs[0].agent_run_id == runs[0].id
        assert jobs[0].id != runs[0].id


@pytest.mark.asyncio
async def test_commit_failure_rolls_back_both_run_and_job(pg_session, pg_session_factory, monkeypatch):
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    user_id, project_id = await seed(pg_session)
    await pg_session.execute(text("CREATE OR REPLACE FUNCTION reject_dispatch_commit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'injected commit failure'; END; $$"))
    await pg_session.execute(text("CREATE CONSTRAINT TRIGGER reject_dispatch_commit AFTER INSERT ON execution_jobs DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reject_dispatch_commit()"))
    await pg_session.commit()
    try:
        async with pg_session_factory() as writer:
            user = await writer.get(User, user_id)
            # asyncpg reports a user-raised PostgreSQL exception as DBAPIError.
            from sqlalchemy.exc import DBAPIError
            with pytest.raises((IntegrityError, DBAPIError), match="injected commit failure"):
                await AgentService(writer).start_run_background(user=user, project_id=project_id, goal="atomic commit")
            await writer.rollback()
        async with pg_session_factory() as reader:
            assert await reader.scalar(select(func.count()).select_from(AgentRun)) == 0
            assert await reader.scalar(select(func.count()).select_from(ExecutionJob)) == 0
    finally:
        await pg_session.execute(text("DROP TRIGGER reject_dispatch_commit ON execution_jobs"))
        await pg_session.execute(text("DROP FUNCTION reject_dispatch_commit()"))
        await pg_session.commit()
