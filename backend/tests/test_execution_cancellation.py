"""Cancellation behavior through run and worker boundaries (R10)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.models.agent_run import AgentRun
from app.models.coding_agent_run import CodingAgentRun
from app.models.execution_job import ExecutionJob, ExecutionJobAction
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User


@pytest.mark.asyncio
async def test_agent_run_cancel_marks_request_without_claiming_process_stopped(
    app_client, db_session, seed_user, seed_project,
):
    run = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="long task",
        execution_mode="durable",
        status="running",
    )
    db_session.add(run)
    await db_session.flush()
    job = ExecutionJob(
        project_id=seed_project.id,
        agent_run_id=run.id,
        lineage_status="bound",
        action=ExecutionJobAction.agent_run.value,
        idempotency_key=f"cancel-{uuid.uuid4()}",
        payload={"run_id": str(run.id)},
        status="running",
        lease_owner="worker-a",
        lease_token=uuid.uuid4(),
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=2),
    )
    db_session.add(job)
    await db_session.flush()

    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://testserver",
    ) as client:
        response = await client.post(f"/api/v1/ai/agents/runs/{run.id}/cancel")
        current = await client.get(f"/api/v1/ai/agents/runs/{run.id}")

    assert response.status_code == 200
    assert response.json() == {
        "run_id": str(run.id), "status": "cancel_requested", "cancel_requested": True,
    }
    assert current.status_code == 200
    assert current.json()["status"] == "running"
    assert current.json()["cancel_requested"] is True
    assert run.status == "running"
    assert job.id != run.id
    assert job.cancel_requested is True
    assert job.status == "running"


@pytest.mark.asyncio
async def test_cancel_can_stop_a_failed_run_requeued_for_retry(
    app_client, db_session, seed_user, seed_project,
):
    run = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id,
        goal="retry then cancel", execution_mode="durable", status="failed",
    )
    db_session.add(run)
    await db_session.flush()
    job = ExecutionJob(
        project_id=seed_project.id, agent_run_id=run.id, lineage_status="bound",
        action=ExecutionJobAction.agent_run.value,
        idempotency_key=f"retry-cancel-{uuid.uuid4()}",
        payload={"run_id": str(run.id)}, status="pending",
    )
    db_session.add(job)
    await db_session.flush()

    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://testserver",
    ) as client:
        response = await client.post(f"/api/v1/ai/agents/runs/{run.id}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["cancel_requested"] is True
    assert job.status == "cancelled"
    assert run.status == "cancelled"


@pytest.mark.asyncio
async def test_project_viewer_cannot_cancel_someone_elses_agent_run(
    app_client, db_session, seed_user,
):
    owner = User(
        username=f"owner-{uuid.uuid4().hex[:8]}",
        email=f"owner-{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(owner)
    await db_session.flush()
    project = Project(
        name="Viewer cannot cancel",
        key=f"VC{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db_session.add(project)
    await db_session.flush()
    db_session.add(ProjectMember(
        project_id=project.id, user_id=seed_user.id, role="viewer",
    ))
    run = AgentRun(
        project_id=project.id,
        user_id=owner.id,
        goal="owner task",
        execution_mode="durable",
        status="running",
    )
    db_session.add(run)
    await db_session.flush()
    job = ExecutionJob(
        project_id=project.id,
        agent_run_id=run.id,
        lineage_status="bound",
        action=ExecutionJobAction.agent_run.value,
        idempotency_key=f"viewer-cancel-{uuid.uuid4()}",
        payload={"run_id": str(run.id)},
        status="running",
        lease_owner="worker-a",
        lease_token=uuid.uuid4(),
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=2),
    )
    db_session.add(job)
    await db_session.flush()

    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://testserver",
    ) as client:
        response = await client.post(f"/api/v1/ai/agents/runs/{run.id}/cancel")

    assert response.status_code == 403
    assert job.cancel_requested is False
    assert run.status == "running"


@pytest.mark.asyncio
async def test_parent_cancel_resolves_run_job_and_cascades_to_coding_children(
    db_session, seed_user, seed_project,
):
    from app.execution.jobs import CancellationOutcome, request_run_cancel

    parent = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id,
        goal="delegate work", execution_mode="durable", status="running",
    )
    db_session.add(parent)
    await db_session.flush()
    parent_job = ExecutionJob(
        project_id=seed_project.id, agent_run_id=parent.id, lineage_status="bound",
        action=ExecutionJobAction.agent_run.value,
        idempotency_key=f"parent-cancel-{uuid.uuid4()}",
        payload={"run_id": str(parent.id)}, status="running",
        lease_owner="worker-a", lease_token=uuid.uuid4(),
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=2),
    )
    db_session.add(parent_job)

    active_child = CodingAgentRun(
        project_id=seed_project.id, parent_run_id=parent.id, user_id=seed_user.id,
        agent_name="test", prompt="active", workspace_path="/tmp/active",
        status="running",
    )
    pending_child = CodingAgentRun(
        project_id=seed_project.id, parent_run_id=parent.id, user_id=seed_user.id,
        agent_name="test", prompt="pending", workspace_path="/tmp/pending",
        status="pending",
    )
    db_session.add_all([active_child, pending_child])
    await db_session.flush()
    active_job = ExecutionJob(
        project_id=seed_project.id, coding_run_id=active_child.id, lineage_status="bound",
        action=ExecutionJobAction.coding_run.value,
        idempotency_key=f"active-child-{uuid.uuid4()}",
        payload={"coding_run_id": str(active_child.id)}, status="running",
        lease_owner="worker-b", lease_token=uuid.uuid4(),
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=2),
    )
    pending_job = ExecutionJob(
        project_id=seed_project.id, coding_run_id=pending_child.id, lineage_status="bound",
        action=ExecutionJobAction.coding_run.value,
        idempotency_key=f"pending-child-{uuid.uuid4()}",
        payload={"coding_run_id": str(pending_child.id)}, status="pending",
    )
    db_session.add_all([active_job, pending_job])
    await db_session.flush()

    outcome = await request_run_cancel(
        db_session, run_id=parent.id, action=ExecutionJobAction.agent_run,
    )
    await db_session.commit()

    assert outcome == CancellationOutcome.cancel_requested
    assert parent_job.id != parent.id
    assert parent_job.cancel_requested is True
    assert parent.status == "running"
    assert active_job.cancel_requested is True
    assert active_job.status == "running"
    assert active_child.status == "running"
    assert pending_job.status == "cancelled"
    assert pending_child.status == "cancelled"
    assert pending_job.finished_cancel is not None


@pytest.mark.asyncio
async def test_coding_run_cancel_endpoint_reports_durable_request(
    app_client, db_session, seed_user, seed_project,
):
    run = CodingAgentRun(
        project_id=seed_project.id, user_id=seed_user.id,
        agent_name="test", prompt="long coding task", workspace_path="/tmp/coding",
        status="running",
    )
    db_session.add(run)
    await db_session.flush()
    job = ExecutionJob(
        project_id=seed_project.id, coding_run_id=run.id, lineage_status="bound",
        action=ExecutionJobAction.coding_run.value,
        idempotency_key=f"coding-cancel-{uuid.uuid4()}",
        payload={"coding_run_id": str(run.id)}, status="running",
        lease_owner="worker-coding", lease_token=uuid.uuid4(),
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=2),
    )
    db_session.add(job)
    await db_session.flush()

    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://testserver",
    ) as client:
        response = await client.post(f"/api/v1/code-agent/runs/{run.id}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "running"
    assert response.json()["cancel_requested"] is True
    assert run.status == "running"
    assert job.id != run.id
    assert job.cancel_requested is True


@pytest.mark.asyncio
async def test_agent_retry_resolves_run_to_distinct_job_id(
    app_client, db_session, seed_user, seed_project, monkeypatch,
):
    from app.execution import retry

    run = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id,
        goal="failed task", execution_mode="durable", status="failed",
    )
    db_session.add(run)
    await db_session.flush()
    job = ExecutionJob(
        project_id=seed_project.id, agent_run_id=run.id, lineage_status="bound",
        action=ExecutionJobAction.agent_run.value,
        idempotency_key=f"retry-map-{uuid.uuid4()}",
        payload={"run_id": str(run.id)}, status="failed",
    )
    db_session.add(job)
    await db_session.flush()
    seen = {}

    async def fake_retry(db, principal, *, job_id, auto):
        seen["job_id"] = job_id
        seen["auto"] = auto
        return {"status": "requeued"}

    monkeypatch.setattr(retry, "retry_failed_job", fake_retry)
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://testserver",
    ) as client:
        response = await client.post(f"/api/v1/ai/agents/runs/{run.id}/retry")

    assert response.status_code == 200
    assert seen == {"job_id": job.id, "auto": False}
