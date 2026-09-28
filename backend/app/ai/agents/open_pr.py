"""``open_pr`` — the single approval gate (ADR-0001, option i).

Per-PR approval: the coding agent ran free in the sandbox; this tool is the
only place a human says "yes, this becomes a PR". It is marked
``requires_approval=True`` so the ReAct runtime pauses the agent run and
creates an :class:`ApprovalRequest`.

Slice behavior (vertical slice, ADR-0001):
- Commits the sandbox worktree changes on a new branch inside the clone.
- Records a rich ApprovalRequest whose payload carries the diff, changed
  files, and the originating coding-agent run id.
- Does NOT yet push to a real GitHub/GitLab remote or call their PR API —
  that is a thicken-phase task (real provider PR creation). The gate
  semantics and HITL wiring are what the slice proves.
"""

from __future__ import annotations

import uuid as _uuid
from typing import Any


from app.ai.agents.code_tools import _resolve_project_workspace, _git
from app.ai.agents.tools import AgentTool, AIService
from app.code_agent.service import CodeAgentError


async def _open_pr_impl(
    svc: AIService,
    project_id: str,
    title: str,
    body: str = "",
    coding_agent_run_id: str | None = None,
) -> dict[str, Any]:
    if not svc.db or not svc.current_user:
        raise CodeAgentError("AIService.db / current_user 未初始化")
    workspace = await _resolve_project_workspace(svc, project_id)

    approved_tree = getattr(svc, "_approval_tree_digest", None)
    if approved_tree:
        from app.approvals.manifest import workspace_tree_digest

        current_tree = await workspace_tree_digest(str(workspace))
        if current_tree != approved_tree:
            return {
                "error": "批准后的工作区文件树已变化，请重新发起审批",
                "workspace_path": str(workspace),
            }

    # Snapshot the current sandbox changes (before committing) so the approval
    # record carries a precise diff regardless of what happens next.
    _rc, status_out, _ = await _git(["status", "--porcelain"], cwd=str(workspace))
    _rc, diff_out, _ = await _git(["diff", "--no-color", "HEAD"], cwd=str(workspace))

    changed_files = [line for line in status_out.splitlines() if line.strip()]
    if not changed_files:
        return {
            "error": "沙箱工作副本无改动，没有可开 PR 的内容",
            "workspace_path": str(workspace),
        }

    # Create a PR branch and commit the changes there. The branch stays inside
    # the isolated clone (origin already removed by _prepare_workspace).
    branch_name = f"agent-pr/{_uuid.uuid4().hex[:8]}"
    await _git(["checkout", "-b", branch_name], cwd=str(workspace))
    await _git(["add", "-A"], cwd=str(workspace))
    commit_msg = f"{title}\n\n{body}".strip() if body else title
    rc, _out, err = await _git(["commit", "-q", "-m", commit_msg], cwd=str(workspace))
    if rc != 0:
        return {"error": f"提交失败: {err}", "workspace_path": str(workspace)}

    head_rev_rc, head_rev, _ = await _git(["rev-parse", "HEAD"], cwd=str(workspace))

    return {
        "action": "open_pr",
        "title": title,
        "body": body,
        "branch": branch_name,
        "head_revision": head_rev.strip(),
        "changed_files": changed_files,
        "diff": diff_out[:20000],
        "coding_agent_run_id": coding_agent_run_id,
        "workspace_path": str(workspace),
        "note": (
            "Slice: changes committed on a branch in the sandbox clone. "
            "Pushing to a real GitHub/GitLab remote and creating the provider "
            "PR is a thicken-phase step."
        ),
    }


open_pr = AgentTool(
    name="open_pr",
    description=(
        "把沙箱工作副本中的当前改动变成一个 PR（人工审批闸口）。"
        "会创建分支并提交改动。需要人工审批后才会被视为\"确认开 PR\"。"
        "编码 Agent 在沙箱内自由运行的成果，只有通过这个工具才能离开沙箱。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "string", "description": "项目 UUID"},
            "title": {"type": "string", "description": "PR 标题"},
            "body": {"type": "string", "description": "PR 描述（可选）"},
            "coding_agent_run_id": {
                "type": "string",
                "description": "可选：对应的 drive_coding_agent 运行 ID，便于追溯",
            },
        },
        "required": ["project_id", "title"],
    },
    run=lambda svc, args: _open_pr_impl(
        svc,
        args["project_id"],
        args["title"],
        args.get("body", ""),
        args.get("coding_agent_run_id"),
    ),
    mutating=True,
    requires_approval=True,  # THE single hard gate (ADR-0001, option i).
)
