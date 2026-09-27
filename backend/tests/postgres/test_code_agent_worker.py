"""Coding runs use durable jobs and isolate each leased attempt."""

import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

import app.ai.agents.drive_coding_agent as drive_mod
from app.ai.agents.service import AgentService
from app.ai.providers.base import AIProvider
from app.ai.service import AIService
from app.code_agent.service import CodeAgentService
from app.core.config import ACPAgentConfig, get_settings
from app.execution.checkpoints import record_tool_intent
from app.execution.jobs import JobLease, claim_due_job
from app.execution.recovery import requeue_expired_job
from app.models.agent_run import AgentRunStep
from app.models.coding_agent_run import CodingAgentRun
from app.models.execution_job import ExecutionJob
from app.models.project import Project
from app.models.repository import Repository
from app.models.user import User


class NoopProvider(AIProvider):
    async def chat_completion(self, messages, **kwargs):
        return "{}"

    async def stream_completion(self, messages, **kwargs):
        yield "{}"


def _repo(tmp_path: Path) -> Path:
    path = tmp_path / "source"
    path.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.test"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    (path / "README.md").write_text("base\n")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=path, check=True)
    return path


@pytest.mark.asyncio
async def test_parent_delegation_enqueues_one_coding_job_and_waits_for_result(
    pg_session_factory, monkeypatch, tmp_path,
):
    settings = get_settings()
    monkeypatch.setattr(settings.execution, "job_dispatch", True)
    monkeypatch.setattr(settings.code_agent, "enabled", True)
    monkeypatch.setattr(settings.code_agent, "default_agent", "mock")
    monkeypatch.setattr(settings.code_agent, "default_timeout_seconds", 60)
    monkeypatch.setattr(settings.code_agent, "workspace_root", str(tmp_path / "workspaces"))
    monkeypatch.setattr(settings.code_agent, "agents", {
        "mock": ACPAgentConfig(
            name="mock", transport="stdio", command=sys.executable,
            args=["-m", "app.code_agent._mock_agent"],
            env={**os.environ, "RDTOOLS_MOCK_MODE": "ok"}, enabled=True,
        ),
    })
    monkeypatch.setattr(CodeAgentService, "_session_factory", pg_session_factory)
    source = _repo(tmp_path)
    async with pg_session_factory() as db:
        user = User(username="code-parent", email="code-parent@example.test")
        db.add(user)
        await db.flush()
        project = Project(name="Code parent", key="CODEP", owner_id=user.id)
        db.add(project)
        await db.flush()
        repo = Repository(project_id=project.id, name="local", url="", local_path=str(source))
        db.add(repo)
        await db.commit()
        user_id, project_id, repository_id = user.id, project.id, repo.id

    async with pg_session_factory() as db:
        repo = await db.get(Repository, repository_id)
        workspace = await CodeAgentService(db)._prepare_workspace(repo)
    async with pg_session_factory() as db:
        user = await db.get(User, user_id)
        parent = await AgentService(db).start_run_background(
            user=user, project_id=project_id, goal="delegate code", max_steps=3,
        )
        parent_job = await db.scalar(select(ExecutionJob).where(
            ExecutionJob.agent_run_id == parent.id,
        ))
        parent_id = parent.id
    async with pg_session_factory() as db:
        claimed = await claim_due_job(db, worker_id="parent-worker", lease_seconds=300)
        assert claimed is not None and claimed.id == parent_job.id
        lease = JobLease(claimed.id, claimed.lease_token, "parent-worker")
        operation_id = uuid.uuid5(parent_id, "step:0")
        args = {"project_id": str(project_id), "prompt": "implement one change"}
        await record_tool_intent(
            db, run_id=parent_id, index=0, tool="drive_coding_agent",
            arguments_json=json.dumps(args), operation_id=operation_id, lease=lease,
        )
        step = await db.scalar(select(AgentRunStep).where(
            AgentRunStep.run_id == parent_id, AgentRunStep.operation_id == operation_id,
        ))
        step.step_status = "effect_started"
        await db.commit()

        async def resolve_workspace(service, pid):
            assert pid == str(project_id)
            return workspace

        monkeypatch.setattr(drive_mod, "_resolve_project_workspace", resolve_workspace)
        service = AIService(provider=NoopProvider(), db=db, current_user=user)
        service._execution_context = {
            "run_id": parent_id, "operation_id": operation_id,
            "lease": lease, "work_item_id": None,
        }
        result = await drive_mod._drive_impl(service, str(project_id), "implement one change")
        repeated = await drive_mod._drive_impl(service, str(project_id), "implement one change")
        assert repeated["coding_agent_run_id"] == result["coding_agent_run_id"]
        persisted_child_job = await db.scalar(select(ExecutionJob).where(
            ExecutionJob.coding_run_id == uuid.UUID(result["coding_agent_run_id"]),
        ))
        assert result["status"] == "completed", (persisted_child_job.status,
                                                     persisted_child_job.error_code,
                                                     persisted_child_job.error_detail,
                                                     persisted_child_job.available_at)
        assert result["diff"]
        assert result["workspace_path"].endswith("-attempt-1")

        children = list(await db.scalars(select(CodingAgentRun).where(
            CodingAgentRun.parent_run_id == parent_id,
        )))
        child_jobs = list(await db.scalars(select(ExecutionJob).where(
            ExecutionJob.coding_run_id == children[0].id,
        )))
        assert len(children) == len(child_jobs) == 1
        assert child_jobs[0].status == "succeeded"
        await db.refresh(step)
        assert step.classification == "durable_child_job"
        assert step.effect_receipt["entity_id"] == str(children[0].id)
        parent_job = await db.get(ExecutionJob, parent_job.id, populate_existing=True)
        parent_job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        parent_job.status = "running"
        await db.commit()
        from app.execution.recovery import recover_expired_jobs
        verdicts = await recover_expired_jobs(db, job_id=parent_job.id)
        assert verdicts[0]["action"] == "start_new_attempt", verdicts
        assert await requeue_expired_job(db, job_id=parent_job.id, backoff_seconds=0)
        await db.commit()
        await db.refresh(step)
        assert step.step_status == "intent_recorded"
        assert step.classification == "durable_child_job"
        assert parent_job.status == "pending"
        assert parent_job.attempt_count == 1

    async with pg_session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(CodingAgentRun).where(
            CodingAgentRun.parent_run_id == parent_id,
        )) == 1
