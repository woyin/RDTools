"""Durable tool effects are exercised across independent PostgreSQL sessions."""

import json
import asyncio
import uuid

import pytest
from sqlalchemy import func, select

from app.ai.agents.tools import get_tool
from app.ai.providers.e2e_stub import E2EStubProvider
from app.ai.service import AIService
from app.models.agent_run import AgentRun, AgentRunStep
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem


async def seed(sessions):
    async with sessions() as db:
        user = User(username="receipts", email="receipts@example.test")
        db.add(user)
        await db.flush()
        project = Project(name="receipts", key="RECEIPT", owner_id=user.id)
        db.add(project)
        await db.flush()
        run = AgentRun(project_id=project.id, user_id=user.id, goal="create exactly once")
        db.add(run)
        await db.commit()
        return run.id, user.id, project.id


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name", ["create_work_item", "create_test_case"])
async def test_replay_of_committed_create_returns_same_receipt_without_another_item(pg_session_factory, tool_name):
    from app.execution.checkpoints import execute_checkpointed_tool
    from app.models.test_case import TestCase as CaseRecord
    entity_model = WorkItem if tool_name == "create_work_item" else CaseRecord

    run_id, user_id, project_id = await seed(pg_session_factory)
    operation_id = uuid.uuid4()
    results = []
    for _ in range(2):
        async with pg_session_factory() as db:
            user = await db.get(User, user_id)
            result = await execute_checkpointed_tool(
                db, run_id=run_id, index=0, operation_id=operation_id,
                tool=get_tool(tool_name),
                arguments={"project_id": str(project_id), "title": "One effect"},
                service=AIService(provider=E2EStubProvider(), db=db, current_user=user),
            )
            results.append(json.loads(result))
    assert results[0]["id"] == results[1]["id"]
    async with pg_session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(entity_model)) == 1
        steps = list(await db.scalars(select(AgentRunStep).where(AgentRunStep.run_id == run_id)))
        assert len(steps) == 1
        assert steps[0].operation_id == operation_id
        assert steps[0].effect_receipt["entity_id"] == results[0]["id"]
        assert steps[0].step_status == "completed"


@pytest.mark.asyncio
async def test_worker_persists_attempt_bound_intent_before_model_tool_call(pg_session_factory, monkeypatch):
    from app.ai.agents.service import AgentService
    from app.core.config import get_settings
    from app.execution.worker import run_worker_poll_once

    class WaitingProvider(E2EStubProvider):
        def __init__(self):
            self.calls = 0
            self.entered, self.release = asyncio.Event(), asyncio.Event()

        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return json.dumps({"thought": "DO_NOT_PERSIST_MODEL_REASONING", "action": {
                    "tool": "clarify_requirement", "arguments": {"requirement_text": "系统很慢"}}, "final": False})
            if self.calls == 2:
                self.entered.set()
                await self.release.wait()
                return '{"questions": ["响应时间目标是多少？"]}'
            return '{"final": true, "answer": "请确认响应时间目标"}'

    _, user_id, project_id = await seed(pg_session_factory)
    provider = WaitingProvider()
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    async with pg_session_factory() as db:
        user = await db.get(User, user_id)
        run = await AgentService(db).start_run_background(user=user, goal="澄清需求", project_id=project_id)
        run_id = run.id
    worker = asyncio.create_task(run_worker_poll_once(pg_session_factory, "checkpoint-worker"))
    try:
        await asyncio.wait_for(provider.entered.wait(), 5)
        async with pg_session_factory() as db:
            step = await db.scalar(select(AgentRunStep).where(AgentRunStep.run_id == run_id))
            assert step is not None
            assert step.operation_id is not None
            assert step.input_hash is not None
            assert step.job_id is not None and step.attempt_id is not None
            assert step.step_status == "intent_recorded"
            assert step.observation is None
        provider.release.set()
        assert await asyncio.wait_for(worker, 5) == 1
        async with pg_session_factory() as db:
            steps = list(await db.scalars(select(AgentRunStep).where(AgentRunStep.run_id == run_id)))
            assert all(s.thought is None for s in steps)
    finally:
        provider.release.set()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_same_operation_rejects_changed_arguments_and_concurrent_create_is_once(pg_session_factory):
    from app.ai.agents.errors import AgentError
    from app.execution.checkpoints import execute_checkpointed_tool

    run_id, user_id, project_id = await seed(pg_session_factory)
    operation_id = uuid.uuid4()
    barrier = asyncio.Barrier(2)

    async def create(title, *, concurrent=False):
        async with pg_session_factory() as db:
            user = await db.get(User, user_id)
            if concurrent:
                await barrier.wait()
            return await execute_checkpointed_tool(
                db, run_id=run_id, index=0, operation_id=operation_id,
                tool=get_tool("create_work_item"),
                arguments={"project_id": str(project_id), "title": title},
                service=AIService(provider=E2EStubProvider(), db=db, current_user=user),
            )

    results = await asyncio.wait_for(asyncio.gather(
        create("One effect", concurrent=True), create("One effect", concurrent=True),
    ), timeout=5)
    assert json.loads(results[0])["id"] == json.loads(results[1])["id"]
    with pytest.raises(AgentError) as conflict:
        await create("Different input")
    assert conflict.value.code == "operation_conflict"
    async with pg_session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(WorkItem)) == 1


@pytest.mark.asyncio
async def test_crash_before_receipt_commit_rolls_back_effect_but_keeps_intent(pg_session_factory):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    from app.execution.checkpoints import execute_checkpointed_tool

    run_id, user_id, project_id = await seed(pg_session_factory)
    operation_id = uuid.uuid4()
    async with pg_session_factory() as db:
        await db.execute(text("""CREATE OR REPLACE FUNCTION reject_receipt() RETURNS trigger AS $$
            BEGIN IF NEW.step_status = 'completed' THEN RAISE EXCEPTION 'receipt write interrupted';
            END IF; RETURN NEW; END; $$ LANGUAGE plpgsql"""))
        await db.execute(text("CREATE TRIGGER reject_receipt BEFORE UPDATE ON agent_run_steps FOR EACH ROW EXECUTE FUNCTION reject_receipt()"))
        await db.commit()
    async with pg_session_factory() as db:
        user = await db.get(User, user_id)
        with pytest.raises(DBAPIError):
            await execute_checkpointed_tool(
                db, run_id=run_id, index=0, operation_id=operation_id,
                tool=get_tool("create_work_item"),
                arguments={"project_id": str(project_id), "title": "Atomic effect"},
                service=AIService(provider=E2EStubProvider(), db=db, current_user=user),
            )
    async with pg_session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(WorkItem)) == 0
        step = await db.scalar(select(AgentRunStep).where(AgentRunStep.run_id == run_id))
        assert step.step_status == "intent_recorded"
        assert step.effect_receipt is None
        await db.execute(text("DROP TRIGGER reject_receipt ON agent_run_steps"))
        await db.commit()
        user = await db.get(User, user_id)
        observation = await execute_checkpointed_tool(
            db, run_id=run_id, index=0, operation_id=operation_id,
            tool=get_tool("create_work_item"),
            arguments={"project_id": str(project_id), "title": "Atomic effect"},
            service=AIService(provider=E2EStubProvider(), db=db, current_user=user),
        )
        assert json.loads(observation)["created"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["revoked", "action", "initiator_disabled", "approver_disabled", "permission", "expired"])
async def test_authorization_change_after_intent_commit_prevents_effect(pg_session_factory, pg_engine, monkeypatch, change):
    from datetime import UTC, datetime
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.approvals.resume import resume_agent_run
    from app.core.config import get_settings
    from app.models.approval import ApprovalRequest

    monkeypatch.setattr(get_settings().ai, "stub_responses", True)
    run_id, user_id, project_id = await seed(pg_session_factory)
    async with pg_session_factory() as db:
        approver = User(username="approver", email="approver@example.test", role="admin")
        db.add(approver)
        await db.flush()
        approver_id = approver.id
        run = await db.get(AgentRun, run_id)
        approval = ApprovalRequest(
            project_id=project_id, requester_id=user_id, approver_id=approver_id,
            entity_type="custom", entity_id=run_id, title="approved create", status="approved",
            decided_at=datetime.now(UTC).replace(tzinfo=None),
            payload_json=json.dumps({"tool": "create_work_item", "arguments": {
                "title": "Must not be created", "project_id": str(project_id),
            }}),
        )
        db.add(approval)
        await db.flush()
        # Resume requires a current approval manifest (commit 21511c9); bind
        # one so this test exercises receipt/authorization behavior.
        from app.approvals.manifest import (
            approved_manifest, build_approval_manifest, canonical_json, manifest_hash,
        )
        manifest = approved_manifest(
            await build_approval_manifest(db, run, approval.payload, tree_digest=None),
            approver_id=approval.approver_id, decided_at=approval.decided_at,
        )
        approval.approval_manifest_json = canonical_json(manifest)
        approval.approval_manifest_hash = manifest_hash(manifest)
        await db.flush()
        run.status, run.approval_request_id = "awaiting_approval", approval.id
        await db.commit()
        approval_id = approval.id

    committed, proceed = asyncio.Event(), asyncio.Event()

    class PauseAfterCommit(AsyncSession):
        """Fault injection at the real transaction boundary, after releasing locks."""
        async def commit(self):
            await super().commit()
            if not committed.is_set():
                committed.set()
                await proceed.wait()

    async def resume():
        async with PauseAfterCommit(pg_engine, expire_on_commit=False) as db:
            return await resume_agent_run(run_id=run_id, approval_id=approval_id, user_id=approver_id, session=db)

    pending = asyncio.create_task(resume())
    try:
        await asyncio.wait_for(committed.wait(), 5)
        async with pg_session_factory() as db:
            step = await db.scalar(select(AgentRunStep).where(AgentRunStep.run_id == run_id))
            assert step.step_status == "intent_recorded"
            approval = await db.get(ApprovalRequest, approval_id)
            if change == "revoked":
                approval.status = "rejected"
            elif change == "action":
                payload = json.loads(approval.payload_json)
                payload["arguments"]["title"] = "Changed after approval"
                approval.payload_json = json.dumps(payload)
            elif change in {"initiator_disabled", "approver_disabled"}:
                principal = await db.get(User, user_id if change == "initiator_disabled" else approver_id)
                principal.is_active = False
            elif change == "permission":
                approver = await db.get(User, approver_id)
                approver.role = "developer"
            else:
                from datetime import timedelta
                run = await db.get(AgentRun, run_id)
                run.created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=365)
            await db.commit()
        proceed.set()
        result = await asyncio.wait_for(pending, 5)
        assert result.status == "failed"
        async with pg_session_factory() as db:
            assert await db.scalar(select(func.count()).select_from(WorkItem)) == 0
    finally:
        proceed.set()
        await asyncio.gather(pending, return_exceptions=True)


@pytest.mark.asyncio
async def test_approval_restart_after_effect_commit_reuses_receipt(pg_session_factory, monkeypatch):
    from datetime import UTC, datetime
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    from app.approvals.resume import resume_agent_run
    from app.core.config import get_settings
    from app.models.approval import ApprovalRequest

    monkeypatch.setattr(get_settings().ai, "stub_responses", True)
    run_id, user_id, project_id = await seed(pg_session_factory)
    async with pg_session_factory() as db:
        run = await db.get(AgentRun, run_id)
        approval = ApprovalRequest(
            project_id=project_id, requester_id=user_id, approver_id=user_id,
            entity_type="custom", entity_id=run_id, title="approved create", status="approved",
            decided_at=datetime.now(UTC).replace(tzinfo=None),
            payload_json=json.dumps({"tool": "create_work_item", "arguments": {
                "title": "Survives restart", "project_id": str(project_id),
            }}),
        )
        db.add(approval)
        await db.flush()
        # Resume requires a current approval manifest (commit 21511c9); bind
        # one so this test exercises receipt-reuse behavior.
        from app.approvals.manifest import (
            approved_manifest, build_approval_manifest, canonical_json, manifest_hash,
        )
        manifest = approved_manifest(
            await build_approval_manifest(db, run, approval.payload, tree_digest=None),
            approver_id=approval.approver_id, decided_at=approval.decided_at,
        )
        approval.approval_manifest_json = canonical_json(manifest)
        approval.approval_manifest_hash = manifest_hash(manifest)
        await db.flush()
        run.status, run.approval_request_id = "awaiting_approval", approval.id
        await db.commit()
        approval_id = approval.id
        await db.execute(text("""CREATE OR REPLACE FUNCTION reject_run_terminal() RETURNS trigger AS $$
            BEGIN IF NEW.status = 'completed' THEN RAISE EXCEPTION 'worker died after effect';
            END IF; RETURN NEW; END; $$ LANGUAGE plpgsql"""))
        await db.execute(text("CREATE TRIGGER reject_run_terminal BEFORE UPDATE ON agent_runs FOR EACH ROW EXECUTE FUNCTION reject_run_terminal()"))
        await db.commit()
    async with pg_session_factory() as db:
        with pytest.raises(DBAPIError):
            await resume_agent_run(run_id=run_id, approval_id=approval_id, user_id=user_id, session=db)
    async with pg_session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(WorkItem)) == 1
        step = await db.scalar(select(AgentRunStep).where(AgentRunStep.run_id == run_id))
        assert step.step_status == "completed"
        assert step.effect_receipt["entity_id"]
        await db.execute(text("DROP TRIGGER reject_run_terminal ON agent_runs"))
        await db.commit()
    async with pg_session_factory() as db:
        run = await resume_agent_run(run_id=run_id, approval_id=approval_id, user_id=user_id, session=db)
        assert run.status == "completed"
        assert await db.scalar(select(func.count()).select_from(WorkItem)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("window", ["before_effect", "after_effect", "after_receipt"])
async def test_killed_process_keeps_external_uncertainty_or_completed_outcome(
    pg_session_factory, tmp_path, window,
):
    """An actual SIGKILL separates the DB from a controlled external writer.

    The writer represents the external tool boundary, not a remote PR acceptance.
    Recovery must consult persisted state, not an in-memory callback/transcript.
    """
    import sys
    from pathlib import Path
    from app.ai.agents.tools import AgentTool
    from app.execution.checkpoints import CheckpointError, execute_checkpointed_tool, plan_resume

    run_id, user_id, project_id = await seed(pg_session_factory)
    operation_id = uuid.uuid4()
    ready, external = tmp_path / "ready", tmp_path / "external-effect"
    script = r'''
import asyncio, json, os, sys, uuid
from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.ai.agents.tools import AgentTool
from app.ai.providers.e2e_stub import E2EStubProvider
from app.ai.service import AIService
from app.execution.checkpoints import execute_checkpointed_tool
from app.models.user import User
async def main():
    run_id, user_id, operation_id, project_id = map(uuid.UUID, sys.argv[1:5])
    window, ready, external = sys.argv[5], Path(sys.argv[6]), Path(sys.argv[7])
    async def effect(service, arguments):
        if window == 'before_effect':
            ready.write_text('ready')
            await asyncio.Event().wait()
        external.write_text('one external effect')
        if window == 'after_effect':
            ready.write_text('ready')
            await asyncio.Event().wait()
        return {'effect_id': 'controlled-external-1'}
    engine = create_async_engine(os.environ['RDTOOLS_TEST_POSTGRES_URL'])
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        user = await db.get(User, user_id)
        await execute_checkpointed_tool(db, run_id=run_id, index=0, operation_id=operation_id,
            tool=AgentTool('open_pr', 'Controlled external writer', {}, effect),
            arguments={'project_id':str(project_id)},
            service=AIService(provider=E2EStubProvider(), db=db, current_user=user))
        ready.write_text('ready')
        await asyncio.Event().wait()
asyncio.run(main())
'''
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", script, str(run_id), str(user_id), str(operation_id), str(project_id),
        window, str(ready), str(external), cwd=Path(__file__).resolve().parents[2],
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(10):
            while not ready.exists() and process.returncode is None:
                await asyncio.sleep(0.02)
        if not ready.exists():
            _, stderr = await process.communicate()
            pytest.fail(stderr.decode())
        process.kill()
        assert await asyncio.wait_for(process.wait(), 5) == -9
    finally:
        if process.returncode is None:
            process.kill()
        await process.communicate()
    assert external.exists() is (window != "before_effect")

    async def must_not_repeat(service, arguments):
        raise AssertionError("external action replayed")

    async with pg_session_factory() as db:
        plan = await plan_resume(db, run_id)
        expected = "skip" if window == "after_receipt" else "needs_verification"
        assert plan["actions"][0]["action"] == expected
        user = await db.get(User, user_id)
        execution = execute_checkpointed_tool(
            db, run_id=run_id, index=0, operation_id=operation_id,
            tool=AgentTool("open_pr", "External replay guard", {}, must_not_repeat),
            arguments={"project_id": str(project_id)},
            service=AIService(provider=E2EStubProvider(), db=db, current_user=user),
        )
        if window == "after_receipt":
            result = await asyncio.wait_for(execution, 5)
            assert json.loads(result)["effect_id"] == "controlled-external-1"
        else:
            with pytest.raises(CheckpointError) as blocked:
                await asyncio.wait_for(execution, 5)
            assert blocked.value.code == "reconciliation_required"
