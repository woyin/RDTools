"""FK ON DELETE behavior for run lineage (R02) on real PostgreSQL.

SQLite does not enforce FK actions by default; the SET NULL deletion policy
is only provable against the production engine.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem
from app.models.coding_agent_run import CodingAgentRun
from app.models.execution_job import ExecutionAttempt, ExecutionJob
from app.models.ai_usage import AIUsageRecord


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", ["cross_project", "both_types", "missing_run", "wrong_action"])
async def test_job_database_constraints_reject_invalid_lineage(pg_session, invalid):
    owner = User(username=f"guard-{uuid.uuid4().hex[:8]}", email=f"{uuid.uuid4().hex}@example.test")
    pg_session.add(owner)
    await pg_session.flush()
    projects = [Project(name=f"P{i}", key=f"P{uuid.uuid4().hex[:8]}", owner_id=owner.id) for i in range(2)]
    pg_session.add_all(projects)
    await pg_session.flush()
    run = AgentRun(project_id=projects[0].id, user_id=owner.id, goal="bound")
    coding = CodingAgentRun(project_id=projects[0].id, user_id=owner.id, agent_name="test", prompt="code", workspace_path="/tmp/test")
    pg_session.add_all([run, coding])
    await pg_session.commit()
    job = ExecutionJob(project_id=projects[1 if invalid == "cross_project" else 0].id,
        agent_run_id=uuid.uuid4() if invalid == "missing_run" else run.id,
        coding_run_id=coding.id if invalid == "both_types" else None,
        lineage_status="bound", action="coding_run" if invalid == "wrong_action" else "agent_run", payload={})
    pg_session.add(job)
    with pytest.raises(IntegrityError):
        await pg_session.commit()
    await pg_session.rollback()


@pytest.mark.asyncio
async def test_usage_cannot_claim_an_attempt_from_another_job(pg_session):
    owner = User(username=f"usage-{uuid.uuid4().hex[:8]}", email=f"{uuid.uuid4().hex}@example.test")
    pg_session.add(owner)
    await pg_session.flush()
    project = Project(name="usage", key=f"P{uuid.uuid4().hex[:8]}", owner_id=owner.id)
    pg_session.add(project)
    await pg_session.flush()
    run = AgentRun(project_id=project.id, user_id=owner.id, goal="usage")
    pg_session.add(run)
    await pg_session.flush()
    jobs = [ExecutionJob(project_id=project.id, agent_run_id=run.id, lineage_status="bound", action="agent_run", payload={}) for _ in range(2)]
    pg_session.add_all(jobs)
    await pg_session.flush()
    attempt = ExecutionAttempt(job_id=jobs[0].id, attempt=1, lease_token=uuid.uuid4(), status="running")
    pg_session.add(attempt)
    await pg_session.commit()
    usage = AIUsageRecord(project_id=project.id, call_id="wrong-attempt", task_type="agent", provider="test", model="test", job_id=jobs[1].id, attempt_id=attempt.id)
    pg_session.add(usage)
    with pytest.raises(IntegrityError):
        await pg_session.commit()
    await pg_session.rollback()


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
