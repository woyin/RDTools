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
from typing import Any

from sqlalchemy import select as _select

from app.ai.agents.code_tools import _resolve_project_workspace
from app.ai.agents.tools import AgentTool, AIService
from app.code_agent.service import CodeAgentError
from app.models.repository import Repository as _RepositoryModel


async def _drive_impl(
    svc: AIService,
    project_id: str,
    prompt: str,
    agent_name: str | None = None,
    timeout_seconds: int | None = None,
) -> dict[str, Any]:
    if not svc.db or not svc.current_user:
        raise CodeAgentError("AIService.db / current_user 未初始化")
    # Reuse (or create) the sandbox workspace already used by read primitives.
    workspace = await _resolve_project_workspace(svc, project_id)
    # Resolve the Repository row to satisfy CodeAgentService.start_run.
    repo_row = (
        await svc.db.execute(
            _select(_RepositoryModel).where(
                _RepositoryModel.project_id == _uuid.UUID(project_id)
            )
        )
    ).scalars().first()
    if repo_row is None:
        raise CodeAgentError(f"项目 {project_id} 没有关联的仓库")

    from app.code_agent.service import CodeAgentService

    code_svc = CodeAgentService(db=svc.db)

    # The workspace for this run already exists (from read primitives or a prior
    # call). start_run would clone again; instead we drive _execute on the
    # existing workspace so all reads + coding happen on the same copy.
    # Reuse start_run's machinery but override the workspace by calling the
    # internal path: create the run row, then _execute against `workspace`.
    from app.models.coding_agent_run import CodingAgentRun, CodingAgentRunStatus
    from app.core.config import get_settings

    settings = get_settings().code_agent
    agent_cfg = code_svc._resolve_agent(agent_name)
    if not agent_cfg.enabled:
        raise CodeAgentError(f"coding agent '{agent_cfg.name}' 已被禁用")
    timeout = timeout_seconds or settings.default_timeout_seconds

    from datetime import UTC, datetime
    from pathlib import Path

    base_rev = await code_svc._git_rev(workspace)

    run = CodingAgentRun(
        repository_id=repo_row.id,
        project_id=repo_row.project_id,
        user_id=svc.current_user.id,
        agent_name=agent_cfg.name,
        prompt=prompt,
        workspace_path=str(workspace),
        base_revision=base_rev,
        status=CodingAgentRunStatus.pending.value,
        timeout_seconds=timeout,
    )
    svc.db.add(run)
    await svc.db.flush()
    run_id = run.id

    # Execute synchronously (within the agent tool call) — the business agent
    # blocks until the coding agent finishes so it can inspect the diff.
    # start_run's detached mode is for direct human use; inside an agent loop we
    # want the result.
    from app.code_agent.service import _LIVE_RUNS, _LiveRun

    task = asyncio.create_task(
        code_svc._execute(run_id, agent_cfg, prompt, str(workspace), timeout)
    )
    _LIVE_RUNS[run_id] = _LiveRun(task=task, session_id=None)
    try:
        await task
    finally:
        _LIVE_RUNS.pop(run_id, None)

    # Commit so the run + events + diff are visible to subsequent tool calls.
    await svc.db.commit()
    refreshed = await svc.db.get(CodingAgentRun, run_id)
    if refreshed is None:
        return {"error": "coding agent 运行记录丢失"}
    changed_files = (
        json.loads(refreshed.changed_files) if refreshed.changed_files else []
    )
    return {
        "coding_agent_run_id": str(run_id),
        "status": refreshed.status,
        "summary": refreshed.summary,
        "diff": refreshed.diff,
        "changed_files": changed_files,
        "error": refreshed.error,
        "workspace_path": refreshed.workspace_path,
    }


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
