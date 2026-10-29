"""``drive_coding_agent`` — the coarse write/execute tool (ADR-0001, Branch A).

This is the bridge that lets the business agent delegate implementation work to
an external coding agent (Claude Code / Codex CLI / ...) running over the
Agent Client Protocol inside the hardened sandbox.

Per ADR-0001:
- The agent runs free inside the sandbox; the single approval gate is
  ``open_pr`` (per-PR approval, option i).
- This tool itself is NOT marked ``requires_approval`` — running the coding
  agent only mutates the throwaway sandbox copy, not any real branch. The
  hardened workspace (origin removed) guarantees the changes cannot escape
  except through ``open_pr``.
- Returns the captured diff + changed files + coding-agent summary so the
  business agent can decide whether to proceed to ``open_pr``.
"""

from __future__ import annotations

import asyncio
import json
import uuid as _uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select as _select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.code_tools import _resolve_project_workspace
from app.ai.agents.tools import AgentTool, AIService
from app.code_agent.service import CodeAgentError
from app.models.coding_agent_run import CodingAgentRun
from app.models.repository import Repository as _RepositoryModel


if TYPE_CHECKING:
    from app.code_agent.service import CodeAgentService
    from app.models.user import User


async def _repository_row(db: AsyncSession, project_id: str) -> _RepositoryModel:
    """Return the repository bound to ``project_id`` or raise."""
    repo_row = (
        await db.execute(
            _select(_RepositoryModel).where(
                _RepositoryModel.project_id == _uuid.UUID(project_id)
            )
        )
    ).scalars().first()
    if repo_row is None:
        raise CodeAgentError(f"项目 {project_id} 没有关联的仓库")
    return repo_row


def _run_payload(run: CodingAgentRun, workspace_path: str | None) -> dict[str, Any]:
    """Shape one coding run as the tool's JSON result."""
    changed_files = json.loads(run.changed_files) if run.changed_files else []
    return {
        "coding_agent_run_id": str(run.id),
        "status": run.status,
        "summary": run.summary,
        "diff": run.diff,
        "changed_files": changed_files,
        "error": run.error,
        "workspace_path": workspace_path,
    }


async def _await_child_job(
    db: AsyncSession,
    run: CodingAgentRun,
    child_job: Any,
    *,
    timeout_seconds: int | None,
    default_timeout_seconds: int,
) -> None:
    """Poll a durable child job until it reaches a terminal state."""
    timeout = timeout_seconds or default_timeout_seconds
    for _ in range(max(timeout * 10, 10)):
        await db.refresh(run)
        await db.refresh(child_job)
        if child_job.status in {"succeeded", "failed", "cancelled"}:
            break
        await asyncio.sleep(0.1)


async def _run_durable_child(
    *,
    db: AsyncSession,
    code_svc: "CodeAgentService",
    user: User,
    repo_row: _RepositoryModel,
    workspace: Path,
    prompt: str,
    agent_name: str | None,
    timeout_seconds: int | None,
    execution_context: dict[str, Any],
) -> dict[str, Any]:
    """Delegate through a durable child job under the caller's context."""
    from app.code_agent.service import CodeAgentService
    from app.execution.jobs import DEFAULT_MAX_CONCURRENT_PER_WORKER, claim_due_job
    from app.execution.worker import AgentJobRunner
    from app.models.agent_run import AgentRunStep
    from app.models.execution_job import ExecutionAttempt, ExecutionJob

    parent_run_id = execution_context["run_id"]
    operation_id = execution_context["operation_id"]
    run = await code_svc.start_run_internal(
        user=user,
        repository_id=repo_row.id,
        prompt=prompt,
        agent_name=agent_name,
        timeout_seconds=timeout_seconds,
        work_item_id=execution_context.get("work_item_id"),
        parent_run_id=parent_run_id,
        operation_id=operation_id,
        workspace_path=str(workspace),
        mode="durable",
    )
    child_job = await db.scalar(_select(ExecutionJob).where(
        ExecutionJob.coding_run_id == run.id,
    ))
    if child_job is None:
        raise CodeAgentError("持久编码委托缺少执行任务")
    parent_step = await db.scalar(_select(AgentRunStep).where(
        AgentRunStep.run_id == parent_run_id,
        AgentRunStep.operation_id == operation_id,
    ))
    if parent_step is None:
        raise CodeAgentError("持久编码委托缺少父步骤")
    parent_step.classification = "durable_child_job"
    parent_step.effect_receipt = {
        "version": 1, "kind": "coding_run_job", "entity_id": str(run.id),
        "job_id": str(child_job.id), "input_hash": parent_step.input_hash,
    }
    # Commit the child outbox row and replay receipt together before a
    # worker can observe and execute the child task.
    await db.commit()

    lease = execution_context["lease"]
    claimed = await claim_due_job(
        db, worker_id=lease.worker_id, job_id=child_job.id,
        max_concurrent=DEFAULT_MAX_CONCURRENT_PER_WORKER + 1,
    )
    if claimed is not None:
        child_token = claimed.lease_token
        if child_token is None:
            raise CodeAgentError("编码委托领取后没有租约令牌")
        await db.commit()
    else:
        child_token = None
        await db.rollback()
    if child_token is not None:
        if CodeAgentService._session_factory is not None:
            child_sessions = CodeAgentService._session_factory
        else:
            from app.core.database import async_session as child_sessions
        await AgentJobRunner(child_sessions).execute(
            job_id=child_job.id, lease_token=child_token, worker_id=lease.worker_id,
        )

    await _await_child_job(
        db,
        run,
        child_job,
        timeout_seconds=timeout_seconds,
        default_timeout_seconds=code_svc._settings.default_timeout_seconds,
    )
    latest_workspace = await db.scalar(_select(ExecutionAttempt.workspace_path).where(
        ExecutionAttempt.job_id == child_job.id,
    ).order_by(ExecutionAttempt.attempt.desc()).limit(1))
    return _run_payload(run, latest_workspace or run.workspace_path)


async def _run_inline(
    *,
    db: AsyncSession,
    code_svc: "CodeAgentService",
    user: User,
    repo_row: _RepositoryModel,
    workspace: Path,
    prompt: str,
    agent_name: str | None,
    timeout_seconds: int | None,
) -> dict[str, Any]:
    """Delegate through an inline run in the reused sandbox workspace."""
    run = await code_svc.start_run_internal(
        user=user,
        repository_id=repo_row.id,
        prompt=prompt,
        agent_name=agent_name,
        timeout_seconds=timeout_seconds,
        workspace_path=str(workspace),
        mode="inline",
    )

    # Commit so the run + events + diff are visible to subsequent tool calls.
    await db.commit()
    refreshed = await db.get(CodingAgentRun, run.id)
    if refreshed is None:
        return {"error": "coding agent 运行记录丢失"}
    return _run_payload(refreshed, refreshed.workspace_path)


async def _drive_impl(
    svc: AIService,
    project_id: str,
    prompt: str,
    agent_name: str | None = None,
    timeout_seconds: int | None = None,
) -> dict[str, Any]:
    db = svc.db
    user = svc.current_user
    if db is None or user is None:
        raise CodeAgentError("AIService.db / current_user 未初始化")
    # Reuse (or create) the sandbox workspace already used by read primitives.
    workspace = await _resolve_project_workspace(svc, project_id)
    repo_row = await _repository_row(db, project_id)

    # R04: delegate through the service's internal interface — explicit
    # workspace reuse, inline execution, no _LIVE_RUNS/_execute pokes.
    from app.code_agent.service import CodeAgentService

    code_svc = CodeAgentService(db=db)
    execution_context = getattr(svc, "_execution_context", None)
    if execution_context is not None:
        return await _run_durable_child(
            db=db,
            code_svc=code_svc,
            user=user,
            repo_row=repo_row,
            workspace=workspace,
            prompt=prompt,
            agent_name=agent_name,
            timeout_seconds=timeout_seconds,
            execution_context=execution_context,
        )
    return await _run_inline(
        db=db,
        code_svc=code_svc,
        user=user,
        repo_row=repo_row,
        workspace=workspace,
        prompt=prompt,
        agent_name=agent_name,
        timeout_seconds=timeout_seconds,
    )


drive_coding_agent = AgentTool(
    name="drive_coding_agent",
    description=(
        "在项目仓库的沙箱副本中启动外部编码 Agent（Claude Code / Codex CLI 等）"
        "执行一个实现任务。Agent 在隔离副本里自由运行（读/写文件、跑命令），"
        "完成后返回改动 diff 与变更文件列表。仅在沙箱内改动，不触碰真实仓库；"
        "若要把改动变成 PR，必须再调用 open_pr（那一步需要人工审批）。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "string", "description": "项目 UUID"},
            "prompt": {
                "type": "string",
                "description": "给编码 Agent 的任务指令（要实现什么、约束等）",
            },
            "agent_name": {
                "type": "string",
                "description": "可选：指定编码 Agent 名称，默认用配置的 default_agent",
            },
            "timeout_seconds": {
                "type": "integer",
                "description": "可选：超时秒数，默认走配置",
            },
        },
        "required": ["project_id", "prompt"],
    },
    run=lambda svc, args: _drive_impl(
        svc,
        args["project_id"],
        args["prompt"],
        args.get("agent_name"),
        args.get("timeout_seconds"),
    ),
    # NOTE: intentionally NOT requires_approval. The sandbox is isolated and
    # origin is removed (ADR-0001). The single approval gate is open_pr.
    requires_approval=False,
    mutating=True,
)
