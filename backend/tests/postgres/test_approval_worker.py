"""Decision and resume races use independent PostgreSQL connections."""

import asyncio
import json
import uuid

import pytest
from sqlalchemy import func, select

from app.approvals.resume import resume_agent_run
from app.approvals.schemas import ApprovalDecision
from app.approvals.manifest import build_approval_manifest, canonical_json, manifest_hash
from app.approvals.service import ApprovalService
from app.core.config import get_settings
from app.execution.worker import run_worker_poll_once
from app.execution.jobs import claim_due_job
from app.execution.recovery import requeue_expired_job
from app.models.agent_run import AgentRun
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.execution_job import ExecutionJob
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem


async def _bind_pending_manifest(db, run, approval):
    manifest = await build_approval_manifest(
        db, run, approval.payload, tree_digest=None,
    )
    approval.approval_manifest_json = canonical_json(manifest)
    approval.approval_manifest_hash = manifest_hash(manifest)
    await db.flush()


@pytest.mark.asyncio
@pytest.mark.ai_native_approval
@pytest.mark.parametrize("duplicate_delivery", [False, True])
async def test_concurrent_decisions_and_resumes_execute_once(
    pg_session_factory, monkeypatch, duplicate_delivery,
):
    monkeypatch.setattr(get_settings().ai, "stub_responses", True)
    async with pg_session_factory() as db:
        user = User(username="reviewer", email="reviewer@example.test")
        db.add(user)
        await db.flush()
        project = Project(name="resume", key="RESUME", owner_id=user.id)
        db.add(project)
        await db.flush()
        run = AgentRun(project_id=project.id, user_id=user.id, goal="create one item",
                       status="awaiting_approval", execution_mode="durable")
        db.add(run)
        await db.flush()
        approval = ApprovalRequest(
            project_id=project.id, requester_id=user.id, entity_type="custom",
            entity_id=run.id, title="Create approved item",
            payload_json=json.dumps({"tool": "create_work_item", "arguments": {
                "title": "Exactly once", "project_id": str(project.id),
            }}),
        )
        db.add(approval)
        await db.flush()
        run.approval_request_id = approval.id
        await _bind_pending_manifest(db, run, approval)
        await db.commit()
        user_id, run_id, approval_id = user.id, run.id, approval.id

    barrier = asyncio.Barrier(2)

    async def decide():
        async with pg_session_factory() as db:
            user = await db.get(User, user_id)
            await barrier.wait()
            decision = await ApprovalService(db).decide_approval(
                approval_id, ApprovalDecision(status=ApprovalStatus.approved), user,
            )
            await db.commit()
            return decision.status

    assert await asyncio.gather(decide(), decide()) == ["approved", "approved"]
    if duplicate_delivery:
        async def deliver_again():
            async with pg_session_factory() as db:
                await barrier.wait()
                result = await resume_agent_run(run_id=run_id, approval_id=approval_id,
                                                user_id=user_id, session=db)
                return result.status
        assert await asyncio.gather(deliver_again(), deliver_again()) == ["completed", "completed"]

    results = await asyncio.gather(
        run_worker_poll_once(pg_session_factory, f"worker-{uuid.uuid4()}"),
        run_worker_poll_once(pg_session_factory, f"worker-{uuid.uuid4()}"),
    )
    assert sum(results) == 1
    async with pg_session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(WorkItem)) == 1
        jobs = list(await db.scalars(select(ExecutionJob)))
        assert len(jobs) == 1
        assert jobs[0].status == "succeeded"
        assert jobs[0].attempt_count == 1
        run = await db.get(AgentRun, run_id)
        assert run.status == "completed"
        assert run.finished_at is not None


@pytest.mark.asyncio
@pytest.mark.ai_native_approval
async def test_expired_approved_job_retries_original_action_once(pg_session_factory, monkeypatch):
    monkeypatch.setattr(get_settings().ai, "stub_responses", True)
    async with pg_session_factory() as db:
        user = User(username="reviewer", email="reviewer@example.test")
        db.add(user)
        await db.flush()
        project = Project(name="resume", key="RESUME", owner_id=user.id)
        db.add(project)
        await db.flush()
        run = AgentRun(project_id=project.id, user_id=user.id, goal="create one item",
                       status="awaiting_approval", execution_mode="durable")
        db.add(run)
        await db.flush()
        approval = ApprovalRequest(
            project_id=project.id, requester_id=user.id, entity_type="custom",
            entity_id=run.id, title="Create approved item",
            payload_json=json.dumps({"tool": "create_work_item", "arguments": {
                "title": "Exactly once", "project_id": str(project.id),
            }}),
        )
        db.add(approval)
        await db.flush()
        run.approval_request_id = approval.id
        await _bind_pending_manifest(db, run, approval)
        await ApprovalService(db).decide_approval(
            approval.id, ApprovalDecision(status=ApprovalStatus.approved), user,
        )
        await db.commit()
        run_id = run.id

    async with pg_session_factory() as db:
        job = await claim_due_job(db, worker_id="dead-worker", lease_seconds=-1)
        assert job is not None and job.payload["kind"] == "approval_resume"
        job_id = job.id
        await db.commit()

    async with pg_session_factory() as db:
        assert await requeue_expired_job(db, job_id=job_id, backoff_seconds=0)
        await db.commit()
    assert await run_worker_poll_once(pg_session_factory, "replacement") == 1
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        run = await db.get(AgentRun, run_id)
        assert job.status == "succeeded" and job.attempt_count == 2
        assert run.status == "completed"
        assert await db.scalar(select(func.count()).select_from(WorkItem)) == 1


@pytest.mark.asyncio
@pytest.mark.ai_native_approval
async def test_expired_approval_job_rejects_changed_action(pg_session_factory, monkeypatch):
    monkeypatch.setattr(get_settings().ai, "stub_responses", True)
    async with pg_session_factory() as db:
        user = User(username="reviewer", email="reviewer@example.test")
        db.add(user)
        await db.flush()
        project = Project(name="resume", key="RESUME", owner_id=user.id)
        db.add(project)
        await db.flush()
        run = AgentRun(project_id=project.id, user_id=user.id, goal="create one item",
                       status="awaiting_approval", execution_mode="durable")
        db.add(run)
        await db.flush()
        approval = ApprovalRequest(
            project_id=project.id, requester_id=user.id, entity_type="custom",
            entity_id=run.id, title="Create approved item",
            payload_json=json.dumps({"tool": "create_work_item", "arguments": {
                "title": "Approved", "project_id": str(project.id),
            }}),
        )
        db.add(approval)
        await db.flush()
        run.approval_request_id = approval.id
        await _bind_pending_manifest(db, run, approval)
        await ApprovalService(db).decide_approval(
            approval.id, ApprovalDecision(status=ApprovalStatus.approved), user,
        )
        await db.commit()
        approval_id = approval.id

    async with pg_session_factory() as db:
        job = await claim_due_job(db, worker_id="dead-worker", lease_seconds=-1)
        job_id = job.id
        await db.commit()
    async with pg_session_factory() as db:
        approval = await db.get(ApprovalRequest, approval_id)
        approval.payload_json = approval.payload_json.replace("Approved", "Unapproved")
        assert not await requeue_expired_job(db, job_id=job_id, backoff_seconds=0)
        await db.commit()
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        assert job.status == "failed" and job.error_code == "input_mismatch"
        assert await db.scalar(select(func.count()).select_from(WorkItem)) == 0
