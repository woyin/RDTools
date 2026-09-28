"""Exact approval bindings for resumable agent actions."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest

import app.models  # noqa: F401
from app.ai.agents.runtime import AgentStep, ApprovalRequired
from app.ai.agents.service import AgentService
from app.ai.agents.tools import get_tool
from app.ai.service import AIService
from app.approvals.schemas import ApprovalDecision
from app.approvals.service import ApprovalService
from app.models.agent_run import AgentRun, AgentRunStatus, ContextBundle, ReviewRecord
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.repository import Repository


async def _git(workspace: Path, *args: str) -> str:
    process = await asyncio.create_subprocess_exec(
        "git", "-C", str(workspace), *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    assert process.returncode == 0, stderr.decode()
    return stdout.decode().strip()


async def _workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    init = await asyncio.create_subprocess_exec("git", "init", "-q", str(workspace))
    assert await init.wait() == 0
    (workspace / "README.md").write_text("# initial\n")
    await _git(workspace, "add", "-A")
    process = await asyncio.create_subprocess_exec(
        "git", "-C", str(workspace), "-c", "user.email=test@example.test",
        "-c", "user.name=Test", "commit", "-q", "-m", "initial",
    )
    assert await process.wait() == 0
    (workspace / "feature.py").write_text("print('reviewed')\n")
    return workspace


async def _create_pending_open_pr(
    db_session, seed_user, seed_project, tmp_path: Path, monkeypatch,
):
    workspace = await _workspace(tmp_path)
    repository = Repository(
        project_id=seed_project.id,
        name="approval-repository",
        url="https://example.test/repository.git",
        default_branch="main",
    )
    db_session.add(repository)
    await db_session.flush()
    run = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="open the reviewed change",
        status=AgentRunStatus.running.value,
        workspace_path=str(workspace),
        input_version="input-v1",
    )
    db_session.add(run)
    await db_session.flush()
    db_session.add(ReviewRecord(
        project_id=seed_project.id,
        snapshot_ref="review-snapshot-123",
        prompt_version="test-v1",
        model_name="deterministic-test",
        review_status="completed",
        covered_files=["feature.py"],
        omitted_files=[],
        findings=[],
    ))
    await db_session.flush()

    async def resolve_workspace(_service, _project_id):
        return workspace

    monkeypatch.setattr(
        "app.ai.agents.code_tools._resolve_project_workspace", resolve_workspace,
    )
    tool = get_tool("open_pr")
    assert tool is not None
    caught = ApprovalRequired(
        tool,
        {
            "project_id": str(seed_project.id),
            "title": "Reviewed change",
            "target_branch": "release/2026.09",
        },
        AgentStep(index=0, thought="request approval", tool="open_pr"),
        extra_payload={
            "snapshot_id": "review-snapshot-123",
            "review_status": "completed",
            "coverage_status": "complete",
            "findings": [],
            "blocking": False,
        },
    )
    ai_service = AIService(provider=object(), db=db_session, current_user=seed_user)
    ai_service._code_workspace_repository_ids = {
        str(seed_project.id): str(repository.id),
    }
    await AgentService(db_session)._pause_for_approval(
        run=run,
        service=ai_service,
        caught=caught,
        project_id=seed_project.id,
        user=seed_user,
        channel=str(run.id),
    )
    approval = await db_session.get(ApprovalRequest, run.approval_request_id)
    assert approval is not None
    return run, approval, workspace, repository


@pytest.mark.asyncio
@pytest.mark.ai_native_approval
async def test_agent_pause_freezes_manifest_for_exact_action_and_tree(
    db_session, seed_user, seed_project, tmp_path, monkeypatch,
):
    run, approval, workspace, repository = await _create_pending_open_pr(
        db_session, seed_user, seed_project, tmp_path, monkeypatch,
    )

    manifest = approval.approval_manifest
    assert manifest is not None
    assert manifest["run_id"] == str(run.id)
    assert manifest["input_version"] == "input-v1"
    assert manifest["action"]["tool"] == "open_pr"
    assert manifest["action"]["arguments"]["target_branch"] == "release/2026.09"
    assert manifest["target"]["branch"] == "release/2026.09"
    assert manifest["target"]["repository_id"] == str(repository.id)
    assert manifest["target"]["default_branch"] == "main"
    assert manifest["review_id"] is not None
    assert manifest["review_snapshot_id"] == "review-snapshot-123"
    assert manifest["tree_digest"] == await _git(workspace, "write-tree")
    assert manifest["policy_version"] == "agent-tool-approval/v1"
    canonical = json.dumps(
        manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode()
    assert approval.approval_manifest_hash == hashlib.sha256(canonical).hexdigest()


@pytest.mark.asyncio
@pytest.mark.ai_native_approval
@pytest.mark.parametrize("change", ["tree", "branch", "action"])
async def test_resume_rejects_approved_snapshot_or_action_changes(
    db_session, seed_user, seed_project, tmp_path, monkeypatch, change,
):
    from app.approvals.resume import resume_agent_run

    run, approval, workspace, _repository = await _create_pending_open_pr(
        db_session, seed_user, seed_project, tmp_path, monkeypatch,
    )
    seed_user.role = "admin"
    await db_session.flush()
    await ApprovalService(db_session).decide_approval(
        approval.id,
        ApprovalDecision(status=ApprovalStatus.approved),
        seed_user,
    )
    await db_session.flush()

    if change == "tree":
        (workspace / "feature.py").write_text("print('unreviewed')\n")
    else:
        payload = approval.payload
        if change == "branch":
            payload["arguments"]["target_branch"] = "main"
        else:
            payload["tool"] = "publish_remote"
        approval.payload_json = json.dumps(payload, ensure_ascii=False)
        await db_session.flush()

    effects: list[str] = []

    class CountingTool:
        name = "open_pr"
        mutating = True
        requires_approval = True
        parameters = {"type": "object", "required": ["project_id", "title"]}

        async def run(self, _service, _arguments):
            effects.append("called")
            return "{}"

    monkeypatch.setattr("app.approvals.resume.get_tool", lambda _name: CountingTool())
    result = await resume_agent_run(
        run_id=run.id,
        approval_id=approval.id,
        user_id=seed_user.id,
        session=db_session,
    )

    assert result is not None
    assert result.status == AgentRunStatus.failed.value
    assert result.error_code == "approval_binding_mismatch"
    assert effects == []
    await db_session.refresh(approval)
    assert approval.status == ApprovalStatus.approved.value


@pytest.mark.asyncio
@pytest.mark.ai_native_approval
async def test_decision_rejects_mutated_frozen_context_bundle(
    db_session, seed_user, seed_project, tmp_path, monkeypatch,
):
    from fastapi import HTTPException

    from app.approvals.manifest import build_approval_manifest, canonical_json, manifest_hash

    run, approval, _workspace, _repository = await _create_pending_open_pr(
        db_session, seed_user, seed_project, tmp_path, monkeypatch,
    )
    material = {
        "schema_version": 1,
        "entries": [],
        "task": {"title": "approved task"},
        "authorization": {},
        "allowed_actions": [],
        "budget": {},
    }
    input_hash = hashlib.sha256(
        json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    bundle = ContextBundle(
        project_id=seed_project.id,
        work_item_id=None,
        created_by=seed_user.id,
        bundle={
            **material, "input_hash": input_hash, "budget_chars": 0,
            "omitted_chars": 0, "missing": [],
        },
        input_hash=input_hash,
        budget_chars=0,
        omitted_chars=0,
        missing=[],
    )
    db_session.add(bundle)
    await db_session.flush()
    run.context_bundle_id = bundle.id
    manifest = await build_approval_manifest(
        db_session,
        run,
        approval.payload,
        tree_digest=approval.payload["tree_digest"],
    )
    approval.approval_manifest_json = canonical_json(manifest)
    approval.approval_manifest_hash = manifest_hash(manifest)
    bundle.bundle = {**bundle.bundle, "task": {"title": "changed after creation"}}
    seed_user.role = "admin"
    await db_session.flush()

    with pytest.raises(HTTPException) as caught:
        await ApprovalService(db_session).decide_approval(
            approval.id,
            ApprovalDecision(status=ApprovalStatus.approved),
            seed_user,
        )

    assert caught.value.status_code == 409
    assert approval.status == ApprovalStatus.pending.value


@pytest.mark.asyncio
@pytest.mark.ai_native_approval
async def test_managed_approval_cannot_be_approved_through_update(
    db_session, seed_user, seed_project, tmp_path, monkeypatch, app_client,
):
    run, approval, _workspace, _repository = await _create_pending_open_pr(
        db_session, seed_user, seed_project, tmp_path, monkeypatch,
    )
    assert run.approval_request_id == approval.id

    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://testserver",
    ) as client:
        response = await client.put(
            f"/api/v1/approvals/{approval.id}", json={"status": "approved"},
        )
    assert response.status_code == 409
    assert approval.status == ApprovalStatus.pending.value


@pytest.mark.asyncio
@pytest.mark.ai_native_approval
async def test_same_content_retry_can_use_the_original_approval(
    db_session, seed_user, seed_project, tmp_path, monkeypatch,
):
    from app.ai.agents.tools import AgentTool
    from app.approvals.resume import resume_agent_run

    run, approval, workspace, _repository = await _create_pending_open_pr(
        db_session, seed_user, seed_project, tmp_path, monkeypatch,
    )
    seed_user.role = "admin"
    await db_session.flush()
    await ApprovalService(db_session).decide_approval(
        approval.id,
        ApprovalDecision(status=ApprovalStatus.approved),
        seed_user,
    )
    assert approval.approval_manifest["approved_by"] == str(seed_user.id)
    assert approval.approval_manifest["approved_at"] == approval.decided_at.isoformat()
    # A failed job retry keeps the same immutable run input and approved tree.
    run.attempt = 2
    await db_session.flush()

    effects: list[dict] = []

    class FakeAIService:
        def __init__(self, provider=None, feature=None, db=None, current_user=None,
                     usage_context=None):
            self.provider = provider
            self.feature = feature
            self.db = db
            self.current_user = current_user
            self.usage_context = usage_context

    async def run_action(_service, arguments):
        effects.append(arguments)
        return json.dumps({"action": "open_pr", "branch": "agent-pr/test"})

    tool = AgentTool(
        name="open_pr",
        description="test local branch commit",
        parameters={"type": "object", "required": ["project_id", "title"]},
        run=run_action,
        mutating=True,
        requires_approval=True,
    )
    monkeypatch.setattr("app.approvals.resume.get_tool", lambda _name: tool)
    monkeypatch.setattr("app.ai.service._get_provider", lambda: object())
    monkeypatch.setattr("app.ai.service.AIService", FakeAIService)

    result = await resume_agent_run(
        run_id=run.id,
        approval_id=approval.id,
        user_id=seed_user.id,
        session=db_session,
    )

    assert result.status == AgentRunStatus.completed.value
    assert result.attempt == 2
    assert len(effects) == 1


@pytest.mark.asyncio
@pytest.mark.ai_native_approval
async def test_open_pr_checks_the_approved_tree_at_the_commit_boundary(
    seed_user, seed_project, tmp_path, monkeypatch,
):
    from types import SimpleNamespace

    from app.ai.agents.open_pr import _open_pr_impl

    workspace = await _workspace(tmp_path)
    branch_before = await _git(workspace, "branch", "--show-current")
    monkeypatch.setattr(
        "app.ai.agents.open_pr._resolve_project_workspace",
        lambda _service, _project_id: _async_result(workspace),
    )
    service = SimpleNamespace(
        db=object(), current_user=seed_user,
        _approval_tree_digest="a-different-approved-tree",
    )

    result = await _open_pr_impl(
        service, str(seed_project.id), "Must remain uncommitted",
    )

    assert "error" in result
    assert "文件树已变化" in result["error"]
    assert await _git(workspace, "branch", "--show-current") == branch_before
    assert await _git(workspace, "rev-list", "--count", "HEAD") == "1"


async def _async_result(value):
    return value
