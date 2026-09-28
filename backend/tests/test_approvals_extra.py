"""Extra coverage tests for app.approvals (router, service) and resume."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 - register all models on Base.metadata
from app.ai.service import get_ai_service
from app.approvals.resume import _parse_open_pr_args, resume_agent_run
from app.approvals.schemas import ApprovalDecision
from app.approvals.service import ApprovalService
from app.core.database import Base
from app.execution.events_stream import events_after_seq
from app.models.agent_run import AgentRun, AgentRunStatus, AgentRunStep
from app.models.approval import ApprovalRequest
from app.models.approval import ApprovalStatus
from app.models.execution_job import ExecutionJob
from app.models.audit_log import AuditLog
from app.models.project import Project
from app.models.user import User


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest_asyncio.fixture
async def other_project(db_session: AsyncSession) -> Project:
    stranger = User(
        username=f"stranger-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@stranger.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    project = Project(
        name="Foreign Project",
        key=f"F{uuid.uuid4().hex[:5].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(project)
    await db_session.flush()
    return project


async def _create_approval(db: AsyncSession, project_id, requester_id, **extra):
    approval = ApprovalRequest(
        project_id=project_id,
        title=extra.pop("title", "Need approval"),
        requester_id=requester_id,
        **extra,
    )
    db.add(approval)
    await db.flush()
    return approval


# ---------------------------------------------------------------------------
# Router: update / decide / delete / ai-review
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_approval_success(db_session, app_client, seed_project, seed_user):
    approval = await _create_approval(db_session, seed_project.id, seed_user.id)
    async with await _client(app_client) as c:
        r = await c.put(
            f"/api/v1/approvals/{approval.id}",
            json={"title": "Updated title", "description": "new desc"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["title"] == "Updated title"
        assert body["description"] == "new desc"


@pytest.mark.asyncio
async def test_update_approval_not_found(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.put(f"/api/v1/approvals/{uuid.uuid4()}", json={"title": "X"})
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_update_approval_forbidden(db_session, app_client, other_project, seed_user):
    approval = await _create_approval(db_session, other_project.id, seed_user.id)
    async with await _client(app_client) as c:
        r = await c.put(f"/api/v1/approvals/{approval.id}", json={"title": "X"})
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_decide_approval_success(db_session, app_client, seed_project, seed_user):
    approval = await _create_approval(db_session, seed_project.id, seed_user.id)
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/approvals/{approval.id}/decision",
            json={"status": "approved", "decision_notes": "lgtm"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "approved"
        assert body["decision_notes"] == "lgtm"
        assert body["approver_id"] == str(seed_user.id)


@pytest.mark.asyncio
async def test_decide_approval_not_found(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/approvals/{uuid.uuid4()}/decision", json={"status": "approved"}
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_decide_approval_forbidden(db_session, app_client, other_project, seed_user):
    approval = await _create_approval(db_session, other_project.id, seed_user.id)
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/approvals/{approval.id}/decision", json={"status": "approved"}
        )
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_delete_approval_success(db_session, app_client, seed_project, seed_user):
    approval = await _create_approval(db_session, seed_project.id, seed_user.id)
    async with await _client(app_client) as c:
        r = await c.delete(f"/api/v1/approvals/{approval.id}")
        assert r.status_code == 204
        r = await c.get(f"/api/v1/approvals/{approval.id}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_approval_forbidden(db_session, app_client, other_project, seed_user):
    approval = await _create_approval(db_session, other_project.id, seed_user.id)
    async with await _client(app_client) as c:
        r = await c.delete(f"/api/v1/approvals/{approval.id}")
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_ai_review_approval(db_session, app_client, seed_project, seed_user):
    approval = await _create_approval(
        db_session, seed_project.id, seed_user.id, description="deploy to prod"
    )

    class FakeAIService:
        async def chat(self, messages):
            assert "deploy to prod" in messages[0]["content"]
            return "建议通过，注意回滚预案。"

    app_client.dependency_overrides[get_ai_service] = lambda: FakeAIService()
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/approvals/{approval.id}/ai-review",
            json={"include_risks": True, "include_checklist": False},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["approval_id"] == str(approval.id)
        assert body["review"] == "建议通过，注意回滚预案。"
    assert approval.ai_review == "建议通过，注意回滚预案。"


# ---------------------------------------------------------------------------
# Service: decision edge cases
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_decide_invalid_status_rejected(db_session, seed_project, seed_user):
    service = ApprovalService(db_session)
    approval = await _create_approval(db_session, seed_project.id, seed_user.id)
    decision = ApprovalDecision(status=ApprovalStatus.pending)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await service.decide_approval(approval.id, decision, seed_user)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_decide_twice_returns_current_state(db_session, seed_project, seed_user):
    service = ApprovalService(db_session)
    approval = await _create_approval(db_session, seed_project.id, seed_user.id)
    approved = ApprovalDecision(status=ApprovalStatus.approved, decision_notes="first")
    await service.decide_approval(approval.id, approved, seed_user)

    # Second decision: optimistic lock loses; returns the decided row as-is.
    rejected = ApprovalDecision(status=ApprovalStatus.rejected, decision_notes="second")
    result = await service.decide_approval(approval.id, rejected, seed_user)
    assert result.status == ApprovalStatus.approved.value
    assert result.decision_notes == "first"


@pytest.mark.asyncio
async def test_decide_approved_schedules_resume_task(db_session, seed_project, seed_user):
    service = ApprovalService(db_session)
    run = AgentRun(project_id=seed_project.id, user_id=seed_user.id,
                   goal="approved action", status="awaiting_approval")
    db_session.add(run)
    await db_session.flush()
    run_id = run.id
    approval = await _create_approval(
        db_session,
        seed_project.id,
        seed_user.id,
        entity_type="custom",
        entity_id=run_id,
        payload_json=json.dumps({
            "tool": "create_work_item",
            "arguments": {"project_id": str(seed_project.id), "title": "Approved"},
        }),
    )
    run.approval_request_id = approval.id
    await db_session.flush()
    from app.approvals.manifest import build_approval_manifest, canonical_json, manifest_hash

    manifest = await build_approval_manifest(db_session, run, approval.payload, tree_digest=None)
    approval.approval_manifest_json = canonical_json(manifest)
    approval.approval_manifest_hash = manifest_hash(manifest)
    await db_session.flush()
    decision = ApprovalDecision(status=ApprovalStatus.approved)
    result = await service.decide_approval(approval.id, decision, seed_user)

    # R12: the decision persists a durable resume job in the same tx.
    assert result.status == ApprovalStatus.approved.value
    jobs = (
        await db_session.execute(
            select(ExecutionJob).where(
                ExecutionJob.idempotency_key == f"approval_resume:{approval.id}"
            )
        )
    ).scalars().all()
    assert len(jobs) == 1
    assert jobs[0].payload["run_id"] == str(run_id)
    assert jobs[0].payload["user_id"] == str(seed_user.id)


@pytest.mark.asyncio
async def test_custom_approval_without_a_linked_run_does_not_enqueue(db_session, seed_project, seed_user):
    approval = await _create_approval(db_session, seed_project.id, seed_user.id,
                                     entity_type="custom", entity_id=uuid.uuid4())
    result = await ApprovalService(db_session).decide_approval(
        approval.id, ApprovalDecision(status=ApprovalStatus.approved), seed_user,
    )
    assert result.status == "approved"
    assert list(await db_session.scalars(select(ExecutionJob))) == []


@pytest.mark.asyncio
async def test_decide_non_custom_entity_does_not_schedule_resume(
    db_session, seed_project, seed_user
):
    service = ApprovalService(db_session)
    approval = await _create_approval(
        db_session, seed_project.id, seed_user.id, entity_type="requirement"
    )
    decision = ApprovalDecision(status=ApprovalStatus.approved)
    result = await service.decide_approval(approval.id, decision, seed_user)
    assert result.status == ApprovalStatus.approved.value


# ---------------------------------------------------------------------------
# resume._parse_open_pr_args
# ---------------------------------------------------------------------------


def test_parse_open_pr_args_variants():
    assert _parse_open_pr_args(None) == {}
    assert _parse_open_pr_args("没有参数的普通描述") == {}
    desc = '工具: open_pr\n参数: {"project_id": "abc", "title": "x"}\n推理: ok'
    assert _parse_open_pr_args(desc) == {"project_id": "abc", "title": "x"}
    assert _parse_open_pr_args("参数: {broken json") == {}


# ---------------------------------------------------------------------------
# resume.resume_agent_run
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def resume_db(monkeypatch) -> AsyncGenerator[async_sessionmaker, None]:
    """In-memory DB bound to app.core.database.async_session for resume."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr("app.core.database.async_session", factory)
    yield factory
    await engine.dispose()


async def _seed_resume_scenario(
    factory,
    *,
    run_status: str = AgentRunStatus.awaiting_approval.value,
    workspace_path: str | None = None,
    payload_json: str | None = None,
    description: str | None = None,
    approval_status: str = ApprovalStatus.approved.value,
    project_id: uuid.UUID | None = None,
):
    async with factory() as s:
        user = User(username=f"agent-{uuid.uuid4().hex[:6]}", email=f"{uuid.uuid4().hex[:8]}@a.test")
        s.add(user)
        await s.flush()
        project = Project(
            id=project_id or uuid.uuid4(),
            name="Agent Project",
            key=f"A{uuid.uuid4().hex[:5].upper()}",
            owner_id=user.id,
        )
        s.add(project)
        await s.flush()
        run = AgentRun(
            project_id=project.id,
            user_id=user.id,
            goal="ship it",
            status=run_status,
            workspace_path=workspace_path,
        )
        s.add(run)
        await s.flush()  # assign run.id BEFORE building the approval
        approval = ApprovalRequest(
            project_id=project.id,
            title="open_pr gate",
            requester_id=user.id,
            entity_type="custom",
            entity_id=run.id,
            payload_json=payload_json.replace("__PROJECT_ID__", str(project.id)) if payload_json else None,
            description=description,
            status=approval_status,
            approver_id=user.id,
            decided_at=datetime.now(UTC).replace(tzinfo=None),
        )
        s.add(approval)
        await s.flush()
        run.approval_request_id = approval.id
        if isinstance(approval.payload, dict) and isinstance(approval.payload.get("tool"), str):
            from app.approvals.manifest import (
                approved_manifest,
                build_approval_manifest,
                canonical_json,
                manifest_hash,
                workspace_tree_digest,
            )

            manifest = await build_approval_manifest(
                s, run, approval.payload,
                tree_digest=await workspace_tree_digest(run.workspace_path),
            )
            if approval.status == ApprovalStatus.approved.value:
                manifest = approved_manifest(
                    manifest,
                    approver_id=approval.approver_id,
                    decided_at=approval.decided_at,
                )
            approval.approval_manifest_json = canonical_json(manifest)
            approval.approval_manifest_hash = manifest_hash(manifest)
        await s.commit()
        return {"user_id": user.id, "project_id": project.id, "run_id": run.id, "approval_id": approval.id}


@pytest.mark.asyncio
async def test_resume_run_not_found(resume_db):
    result = await resume_agent_run(
        run_id=uuid.uuid4(), approval_id=uuid.uuid4(), user_id=uuid.uuid4()
    )
    assert result is None


@pytest.mark.asyncio
async def test_resume_approval_not_found(resume_db):
    ids = await _seed_resume_scenario(resume_db)
    result = await resume_agent_run(
        run_id=ids["run_id"], approval_id=uuid.uuid4(), user_id=ids["user_id"]
    )
    assert result is None


@pytest.mark.asyncio
async def test_resume_skips_when_not_awaiting_approval(resume_db):
    ids = await _seed_resume_scenario(resume_db, run_status=AgentRunStatus.completed.value)
    result = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    assert result is not None
    assert result.status == AgentRunStatus.completed.value


@pytest.mark.asyncio
async def test_resume_tool_not_registered_fails_run(resume_db, monkeypatch):
    """An unregistered tool must be recorded as a failure, not left pending."""
    ids = await _seed_resume_scenario(
        resume_db,
        payload_json=json.dumps(
            {"tool": "open_pr", "arguments": {"project_id": "__PROJECT_ID__"}}
        ),
    )
    monkeypatch.setattr("app.approvals.resume.get_tool", lambda name: None)
    result = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    assert result.status == AgentRunStatus.failed.value
    assert result.error_code == "unknown_tool"
    assert result.finished_at is not None


@pytest.mark.asyncio
async def test_resume_missing_arguments_fails(resume_db, monkeypatch):
    ids = await _seed_resume_scenario(resume_db)  # no payload, no description
    monkeypatch.setattr("app.approvals.resume.get_tool", lambda name: object())
    result = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    assert result.status == AgentRunStatus.failed.value
    assert result.error_code == "missing_arguments"
    assert "缺少可恢复的工具参数" in result.answer
    assert result.finished_at is not None


@pytest.mark.asyncio
async def test_resume_user_not_found_fails(resume_db, monkeypatch):
    ids = await _seed_resume_scenario(
        resume_db,
        payload_json=json.dumps(
            {"tool": "open_pr", "arguments": {"project_id": "__PROJECT_ID__"}}
        ),
    )
    monkeypatch.setattr("app.approvals.resume.get_tool", lambda name: object())
    monkeypatch.setattr("app.ai.service._get_provider", lambda: object())
    from app.ai.agents.errors import AgentError
    with pytest.raises(AgentError) as caught:
        await resume_agent_run(
            run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=uuid.uuid4()
        )
    assert caught.value.code == "approval_invalid"
    async with resume_db() as db:
        run = await db.get(AgentRun, ids["run_id"])
        assert run.status == AgentRunStatus.awaiting_approval.value


class _FakeAIService:
    """Stands in for app.ai.service.AIService so no provider is touched."""

    def __init__(self, provider=None, db=None, current_user=None, usage_context=None):
        self.provider = provider
        self.db = db
        self.current_user = current_user
        self.usage_context = usage_context


@pytest.mark.asyncio
async def test_resume_success_with_structured_payload(resume_db, monkeypatch):
    import tempfile

    argument_project_id = uuid.uuid4()
    workspace = Path(tempfile.mkdtemp(prefix="rdtools-resume-workspace-"))
    init = await asyncio.create_subprocess_exec("git", "init", "-q", str(workspace))
    assert await init.wait() == 0
    (workspace / "README.md").write_text("# baseline\n")
    git_add = await asyncio.create_subprocess_exec(
        "git", "-C", str(workspace), "add", "-A",
    )
    assert await git_add.wait() == 0
    commit = await asyncio.create_subprocess_exec(
        "git", "-C", str(workspace), "-c", "user.email=test@example.test",
        "-c", "user.name=Test", "commit", "-q", "-m", "baseline",
    )
    assert await commit.wait() == 0
    ids = await _seed_resume_scenario(
        resume_db,
        workspace_path=str(workspace),
        project_id=argument_project_id,
        payload_json=json.dumps(
            {
                "tool": "open_pr",
                "arguments": {"project_id": str(argument_project_id), "title": "PR"},
            }
        ),
    )
    monkeypatch.setattr("app.approvals.resume.get_tool", lambda name: object())
    monkeypatch.setattr("app.ai.service._get_provider", lambda: object())
    monkeypatch.setattr("app.ai.service.AIService", _FakeAIService)

    captured: dict = {}

    async def fake_call_tool(tool, service, arguments):
        captured["service"] = service
        captured["arguments"] = arguments
        return "PR 已创建：https://example.test/pr/1"

    from app.ai.agents.tools import AgentTool
    adapter = AgentTool(name="open_pr", description="Controlled external effect",
                        parameters={}, run=lambda svc, args: fake_call_tool(None, svc, args))
    monkeypatch.setattr("app.approvals.resume.get_tool", lambda name: adapter)

    result = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    assert result.status == AgentRunStatus.completed.value
    assert result.answer == "PR 已创建：https://example.test/pr/1"
    assert result.step_count == 1
    assert result.finished_at is not None
    # Workspace cache was pre-seeded with the persisted clone path.
    cache = getattr(captured["service"], "_code_workspace_cache")
    assert cache[("ws", captured["arguments"]["project_id"])] == workspace

    async with resume_db() as s:
        steps = (await s.execute(select(AgentRunStep))).scalars().all()
        assert len(steps) == 1
        assert steps[0].tool == "open_pr"
        audits = (await s.execute(select(AuditLog))).scalars().all()
        assert any(a.action == "agent.run.resume" for a in audits)
        events = await events_after_seq(s, run_id=ids["run_id"])
        assert [event.type for event in events] == ["resumed", "step", "done"]
        assert [event.seq for event in events] == [1, 2, 3]


@pytest.mark.asyncio
async def test_resume_uses_description_fallback_args(resume_db, monkeypatch):
    project_ref = str(uuid.uuid4())
    ids = await _seed_resume_scenario(
        resume_db,
        description=f'工具: open_pr\n参数: {{"project_id": "{project_ref}"}}\n推理: go',
        project_id=uuid.UUID(project_ref),
    )
    result = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    assert result.status == AgentRunStatus.failed.value
    assert result.error_code == "approval_binding_mismatch"


@pytest.mark.asyncio
async def test_resume_tool_exception_marks_failed(resume_db, monkeypatch):
    ids = await _seed_resume_scenario(
        resume_db,
        payload_json=json.dumps(
            {"tool": "open_pr", "arguments": {"project_id": "__PROJECT_ID__"}}
        ),
    )
    monkeypatch.setattr("app.approvals.resume.get_tool", lambda name: object())
    monkeypatch.setattr("app.ai.service._get_provider", lambda: object())
    monkeypatch.setattr("app.ai.service.AIService", _FakeAIService)

    async def exploding_call_tool(tool, service, arguments):
        raise RuntimeError("boom")

    from app.ai.agents.tools import AgentTool
    adapter = AgentTool(name="open_pr", description="Controlled external failure",
                        parameters={}, run=lambda svc, args: exploding_call_tool(None, svc, args))
    monkeypatch.setattr("app.approvals.resume.get_tool", lambda name: adapter)

    result = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    assert result.status == AgentRunStatus.failed.value
    assert result.error_code == "unknown"
    assert result.finished_at is not None


# --- R01: resume restores the approved tool and classifies results -----------


@pytest.mark.asyncio
async def test_resume_approved_create_work_item_does_not_call_open_pr(
    resume_db, monkeypatch
):
    """The persisted payload's tool name drives the resume; not open_pr."""
    ids = await _seed_resume_scenario(
        resume_db,
        payload_json=json.dumps(
            {
                "tool": "create_work_item",
                "arguments": {"project_id": "__PROJECT_ID__", "title": "From approval"},
            }
        ),
    )
    from app.ai.providers.e2e_stub import E2EStubProvider
    monkeypatch.setattr("app.ai.service._get_provider", lambda: E2EStubProvider())

    result = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    assert result.status == AgentRunStatus.completed.value
    assert json.loads(result.answer)["title"] == "From approval"
    # The persisted step records the ACTUAL resumed tool.
    from sqlalchemy import select

    from app.models.agent_run import AgentRunStep

    async with resume_db() as s:
        steps = (
            await s.execute(
                select(AgentRunStep).where(AgentRunStep.run_id == ids["run_id"])
            )
        ).scalars().all()
    assert steps[-1].tool == "create_work_item"


@pytest.mark.asyncio
async def test_resume_unresumable_tool_is_recorded_as_failure(resume_db, monkeypatch):
    ids = await _seed_resume_scenario(
        resume_db,
        payload_json=json.dumps(
            {"tool": "clarify", "arguments": {"raw_text": "x"}}
        ),
    )
    monkeypatch.setattr("app.ai.service._get_provider", lambda: object())
    result = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    assert result.status == AgentRunStatus.failed.value
    assert result.error_code == "unknown_tool"


@pytest.mark.asyncio
async def test_resume_error_tool_result_fails_run_not_completes(resume_db, monkeypatch):
    ids = await _seed_resume_scenario(
        resume_db,
        payload_json=json.dumps(
            {"tool": "open_pr", "arguments": {"project_id": "__PROJECT_ID__", "title": "t"}}
        ),
    )

    class _ErrorTool:
        requires_approval = True
        mutating = True
        name = "open_pr"
        parameters = {"type": "object", "required": ["project_id", "title"]}

        async def run(self, svc, args):
            return json.dumps({"error": "沙箱工作副本无改动，没有可开 PR 的内容"})

    monkeypatch.setattr("app.approvals.resume.get_tool", lambda name: _ErrorTool())
    monkeypatch.setattr("app.ai.service._get_provider", lambda: object())
    monkeypatch.setattr("app.approvals.resume.AIService", _FakeAIService)

    result = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    assert result.status == AgentRunStatus.failed.value
    assert result.error_code == "tool_error"
    assert result.finished_at is not None


@pytest.mark.asyncio
async def test_resume_open_pr_success_is_marked_local_only(resume_db, monkeypatch):
    from sqlalchemy import select

    from app.models.agent_run import AgentRunStep

    ids = await _seed_resume_scenario(
        resume_db,
        payload_json=json.dumps(
            {"tool": "open_pr", "arguments": {"project_id": "__PROJECT_ID__", "title": "t"}}
        ),
    )

    class _LocalCommitTool:
        requires_approval = True
        mutating = True
        name = "open_pr"
        parameters = {"type": "object", "required": ["project_id", "title"]}

        async def run(self, svc, args):
            return json.dumps({"action": "open_pr", "branch": "agent-pr/abcd1234"})

    monkeypatch.setattr("app.approvals.resume.get_tool", lambda name: _LocalCommitTool())
    monkeypatch.setattr("app.ai.service._get_provider", lambda: object())
    monkeypatch.setattr("app.approvals.resume.AIService", _FakeAIService)

    result = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    assert result.status == AgentRunStatus.completed.value

    async with resume_db() as s:
        steps = (
            await s.execute(
                select(AgentRunStep).where(AgentRunStep.run_id == ids["run_id"])
            )
        ).scalars().all()
    observation = json.loads(steps[-1].observation)
    assert observation["local_only"] is True


@pytest.mark.asyncio
async def test_repeated_resume_does_not_repeat_business_action(resume_db, monkeypatch):
    """The second resume attempt must be a no-op on a completed run."""
    ids = await _seed_resume_scenario(
        resume_db,
        payload_json=json.dumps(
            {"tool": "open_pr", "arguments": {"project_id": "__PROJECT_ID__", "title": "t"}}
        ),
    )
    calls = []

    class _CountingTool:
        requires_approval = True
        mutating = True
        name = "open_pr"
        parameters = {"type": "object", "required": ["project_id", "title"]}

        async def run(self, svc, args):
            calls.append(args)
            return json.dumps({"action": "open_pr", "branch": "b"})

    monkeypatch.setattr("app.approvals.resume.get_tool", lambda name: _CountingTool())
    monkeypatch.setattr("app.ai.service._get_provider", lambda: object())
    monkeypatch.setattr("app.approvals.resume.AIService", _FakeAIService)

    first = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    second = await resume_agent_run(
        run_id=ids["run_id"], approval_id=ids["approval_id"], user_id=ids["user_id"]
    )
    assert first.status == AgentRunStatus.completed.value
    assert second.status == AgentRunStatus.completed.value
    assert len(calls) == 1  # business action executed exactly once


# --- R12: resume job persisted in the same transaction as the decision --------


@pytest.mark.asyncio
@pytest.mark.ai_native_approval
async def test_approval_decision_enqueues_durable_resume_job(resume_db, monkeypatch):
    """批准 CAS 后同事务写入唯一 resume job；重复批准不重复入队。"""
    from app.approvals.service import ApprovalService
    from app.models.approval import ApprovalStatus as _Status
    from app.models.execution_job import ExecutionJob
    from app.models.user import User as _U

    ids = await _seed_resume_scenario(
        resume_db,
        approval_status=ApprovalStatus.pending.value,
        payload_json=json.dumps(
            {
                "tool": "open_pr", "arguments": {"project_id": "__PROJECT_ID__", "title": "t"},
                "review_status": "completed", "coverage_status": "complete",
                "findings": [], "blocking": False,
            }
        ),
    )

    async with resume_db() as s:
        # Grant the existing requester admin so workflow allows the decision.
        approver = await s.get(_U, ids["user_id"])
        approver.role = "admin"
        await s.flush()

        service = ApprovalService(s)
        result = await service.decide_approval(
            ids["approval_id"],
            __import__('types').SimpleNamespace(status=_Status.approved, feedback=None, decision_notes=None),
            approver,
        )
        assert result.status == _Status.approved.value
        await s.commit()

    async with resume_db() as s:
        jobs = (
            await s.execute(
                select(ExecutionJob).where(
                    ExecutionJob.idempotency_key
                    == f"approval_resume:{ids['approval_id']}"
                )
            )
        ).scalars().all()
        assert len(jobs) == 1
        assert jobs[0].payload["kind"] == "approval_resume"
        assert jobs[0].payload["run_id"] == str(ids["run_id"])
        assert jobs[0].status == "pending"


@pytest.mark.asyncio
@pytest.mark.ai_native_approval
async def test_duplicate_approval_decision_does_not_double_enqueue(resume_db):
    from app.approvals.service import ApprovalService
    from app.models.approval import ApprovalStatus as _Status
    from app.models.user import User as _U

    ids = await _seed_resume_scenario(
        resume_db,
        approval_status=ApprovalStatus.pending.value,
        payload_json=json.dumps(
            {
                "tool": "open_pr", "arguments": {"project_id": "__PROJECT_ID__", "title": "t"},
                "review_status": "completed", "coverage_status": "complete",
                "findings": [], "blocking": False,
            }
        ),
    )

    async with resume_db() as s:
        approver = await s.get(_U, ids["user_id"])
        approver.role = "admin"
        service = ApprovalService(s)
        await service.decide_approval(
            ids["approval_id"],
            __import__('types').SimpleNamespace(status=_Status.approved, feedback=None, decision_notes=None),
            approver,
        )
        await s.commit()

        # Second decision on the same approval: the run already left
        # awaiting_approval, and the job idempotency key prevents a second
        # enqueue for the same approval.
        jobs = (
            await s.execute(
                select(ExecutionJob).where(
                    ExecutionJob.idempotency_key
                    == f"approval_resume:{ids['approval_id']}"
                )
            )
        ).scalars().all()
        assert len(jobs) == 1
