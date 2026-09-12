"""FK ON DELETE behavior for run lineage (R02) on real PostgreSQL.

SQLite does not enforce FK actions by default; the SET NULL deletion policy
is only provable against the production engine.
"""

import uuid

import pytest
from sqlalchemy import select

from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem


@pytest.mark.asyncio
async def test_deleting_work_item_keeps_run_history(pg_session, pg_session_factory):
    user = User(
        username=f"fk-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    pg_session.add(user)
    await pg_session.flush()
    project = Project(
        name=f"FK-{uuid.uuid4().hex[:6]}",
        key=f"FK{uuid.uuid4().hex[:5].upper()}",
        owner_id=user.id,
    )
    pg_session.add(project)
    await pg_session.flush()
    item = WorkItem(title="doomed", project_id=project.id, reporter_id=user.id)
    pg_session.add(item)
    await pg_session.flush()
    run = AgentRun(
        user_id=user.id, goal="history keeper",
        status=AgentRunStatus.completed.value, work_item_id=item.id,
    )
    pg_session.add(run)
    await pg_session.commit()
    run_id = run.id

    await pg_session.delete(item)
    await pg_session.commit()

    async with pg_session_factory() as verifier:
        loaded = (
            await verifier.execute(select(AgentRun).where(AgentRun.id == run_id))
        ).scalar_one()
        assert loaded.work_item_id is None  # link cleared by SET NULL
        assert loaded.goal == "history keeper"  # run history preserved
