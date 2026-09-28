"""Code read primitives for the business agent (ADR-0001, Branch A).

These give the business agent read-only visibility into a project's codebase
so it can plan and write precise delegation prompts for ``drive_coding_agent``.
They operate on the SAME sandboxed per-run clone used by the coding agent
(never on a real working tree).

All tools here are non-mutating and require no approval — semantics is
"collect information", matching the read-side classification in ADR-0001.
"""

from __future__ import annotations

import asyncio
import uuid as _uuid
from pathlib import Path as _Path
from typing import Any

from sqlalchemy import select as _select

from app.ai.agents.tools import AgentTool, AIService
from app.code_agent.service import CodeAgentError
from app.models.repository import Repository as _RepositoryModel


# Per-AIService cache of sandboxed workspaces, keyed by project_id.
_WORKSPACE_ATTR = "_code_workspace_cache"


async def _resolve_project_workspace(svc: AIService, project_id: str) -> _Path:
    """Resolve (and memoize) a sandboxed clone for ``project_id``.

    Reusing one working copy across all read primitives within an AIService
    keeps repeated reads cheap. The clone is hardened (origin removed) by
    :meth:`CodeAgentService._prepare_workspace`.
    """
    cache: dict[tuple[str, str], _Path] | None = getattr(svc, _WORKSPACE_ATTR, None)
    if cache is None:
        cache = {}
        setattr(svc, _WORKSPACE_ATTR, cache)
    key = ("ws", project_id)
    if key in cache:
        return cache[key]
    if not svc.db:
        raise CodeAgentError("AIService.db 未初始化，无法查询仓库")
    repo_row = (
        await svc.db.execute(
            _select(_RepositoryModel).where(
                _RepositoryModel.project_id == _uuid.UUID(project_id)
            ).order_by(_RepositoryModel.created_at, _RepositoryModel.id)
        )
    ).scalars().first()
    if repo_row is None:
        raise CodeAgentError(f"项目 {project_id} 没有关联的仓库")
    repository_ids = getattr(svc, "_code_workspace_repository_ids", None)
    if repository_ids is None:
        repository_ids = {}
        setattr(svc, "_code_workspace_repository_ids", repository_ids)
    repository_ids[project_id] = str(repo_row.id)
    from app.code_agent.service import CodeAgentService
    from app.core.config import get_settings

    code_svc = CodeAgentService.__new__(CodeAgentService)
    code_svc.db = svc.db
    code_svc._settings = get_settings().code_agent
    # ADR-0002: surface clone failures as a structured AgentError so the
    # service-layer except block can record `sandbox_clone_failed` on the
    # run.  Wrap here (not inside _prepare_workspace) so code_agent/ stays
    # free of any ai.agents dependency.
    try:
        workspace = await code_svc._prepare_workspace(repo_row)
    except CodeAgentError as exc:
        from app.ai.agents.errors import AgentError, SANDBOX_CLONE_FAILED
        raise AgentError(
            SANDBOX_CLONE_FAILED,
            f"沙箱工作区准备失败：{exc}",
            cause=exc,
        ) from exc
    cache[key] = workspace
    return workspace


def _ensure_within(workspace: _Path, path: str) -> _Path | None:
    workspace_resolved = workspace.resolve()
    target = (workspace_resolved / path).resolve()
    if target != workspace_resolved and not str(target).startswith(str(workspace_resolved) + "/"):
        return None
    return target


async def _git(args: list[str], cwd: str) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        "git", *args, cwd=cwd,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


async def _read_file_impl(svc: AIService, project_id: str, path: str) -> dict[str, Any]:
    workspace = await _resolve_project_workspace(svc, project_id)
    target = _ensure_within(workspace, path)
    if target is None:
        return {"error": "路径越界，必须位于仓库根目录内"}
    if not target.is_file():
        return {"error": f"文件不存在: {path}"}
    try:
        content = target.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        return {"error": f"读取失败: {exc}"}
    return {"path": path, "content": content, "size": len(content)}


async def _list_directory_impl(svc: AIService, project_id: str, path: str) -> dict[str, Any]:
    workspace = await _resolve_project_workspace(svc, project_id)
    target = _ensure_within(workspace, path) if path else workspace
    if target is None:
        return {"error": "路径越界"}
    if not target.is_dir():
        return {"error": f"目录不存在: {path}"}
    entries = []
    for child in sorted(target.iterdir()):
        if child.name == ".git":
            continue
        entries.append({
            "name": child.name,
            "type": "dir" if child.is_dir() else "file",
            "size": child.stat().st_size if child.is_file() else None,
        })
    return {"path": path or ".", "entries": entries}


async def _search_code_impl(svc: AIService, project_id: str, pattern: str, max_results: int) -> dict[str, Any]:
    workspace = await _resolve_project_workspace(svc, project_id)
    _rc, out, _err = await _git(["grep", "-n", "-E", "--", pattern], cwd=str(workspace))
    matches: list[dict[str, Any]] = []
    for line in out.splitlines():
        if len(matches) >= max_results:
            break
        parts = line.split(":", 2)
        if len(parts) >= 3:
            matches.append({"path": parts[0], "line": int(parts[1]), "content": parts[2]})
        elif len(parts) == 2:
            matches.append({"path": parts[0], "line": 0, "content": parts[1]})
    return {"pattern": pattern, "match_count": len(matches), "matches": matches}


async def _get_git_status_impl(svc: AIService, project_id: str) -> dict[str, Any]:
    workspace = await _resolve_project_workspace(svc, project_id)
    _rc, out, _err = await _git(["status", "--porcelain"], cwd=str(workspace))
    changes = [line for line in out.splitlines() if line.strip()]
    return {"changed_files": changes, "clean": not changes}


async def _get_diff_impl(svc: AIService, project_id: str, staged: bool) -> dict[str, Any]:
    workspace = await _resolve_project_workspace(svc, project_id)
    args = ["diff", "--no-color"]
    if staged:
        args.append("--cached")
    _rc, out, _err = await _git(args, cwd=str(workspace))
    return {"staged": staged, "diff": out, "empty": not out.strip()}


# Whitelisted test runners. Arguments are fixed to prevent shell injection.
_TEST_WHITELIST: dict[str, list[str]] = {
    "pytest": ["python", "-m", "pytest", "-q", "--no-header", "--tb=short"],
    "npm": ["npm", "test", "--", "--silent"],
    "go": ["go", "test", "./..."],
}


async def _run_tests_impl(svc: AIService, project_id: str, command_key: str) -> dict[str, Any]:
    if command_key not in _TEST_WHITELIST:
        return {
            "error": f"不支持的测试命令 '{command_key}'",
            "allowed": list(_TEST_WHITELIST.keys()),
        }
    workspace = await _resolve_project_workspace(svc, project_id)
    argv = _TEST_WHITELIST[command_key]
    proc = await asyncio.create_subprocess_exec(
        *argv, cwd=str(workspace),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=600)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return {"command_key": command_key, "timed_out": True, "timeout_seconds": 600}
    return {
        "command_key": command_key,
        "command": " ".join(argv),
        "exit_code": proc.returncode,
        "stdout": out.decode(errors="replace")[-8000:],
        "stderr": err.decode(errors="replace")[-4000:],
        "passed": proc.returncode == 0,
    }


read_file = AgentTool(
    name="read_file",
    description="读取项目代码库中的一个文件内容（只读，运行在隔离的沙箱副本上）。",
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "string", "description": "项目 UUID"},
            "path": {"type": "string", "description": "相对仓库根的文件路径"},
        },
        "required": ["project_id", "path"],
    },
    run=lambda svc, args: _read_file_impl(svc, args["project_id"], args["path"]),
)

list_directory = AgentTool(
    name="list_directory",
    description="列出项目代码库中某个目录下的文件与子目录（只读）。",
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "string", "description": "项目 UUID"},
            "path": {"type": "string", "description": "相对仓库根的目录路径，留空表示根目录"},
        },
        "required": ["project_id"],
    },
    run=lambda svc, args: _list_directory_impl(svc, args["project_id"], args.get("path", "")),
)

search_code = AgentTool(
    name="search_code",
    description="在项目代码库中用正则或固定字符串搜索（类似 ripgrep / grep，只读）。",
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "string", "description": "项目 UUID"},
            "pattern": {"type": "string", "description": "搜索模式（正则）"},
            "max_results": {"type": "integer", "description": "最多返回匹配数，默认 50"},
        },
        "required": ["project_id", "pattern"],
    },
    run=lambda svc, args: _search_code_impl(
        svc, args["project_id"], args["pattern"], args.get("max_results", 50)
    ),
)

get_git_status = AgentTool(
    name="get_git_status",
    description="查看沙箱工作副本当前的 git 状态（未提交改动，只读）。",
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "string", "description": "项目 UUID"},
        },
        "required": ["project_id"],
    },
    run=lambda svc, args: _get_git_status_impl(svc, args["project_id"]),
)

get_diff = AgentTool(
    name="get_diff",
    description="查看沙箱工作副本相对 HEAD 的改动 diff（只读）。",
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "string", "description": "项目 UUID"},
            "staged": {"type": "boolean", "description": "是否只看已暂存的改动，默认 false"},
        },
        "required": ["project_id"],
    },
    run=lambda svc, args: _get_diff_impl(svc, args["project_id"], args.get("staged", False)),
)

run_tests = AgentTool(
    name="run_tests",
    description=(
        "在沙箱工作副本中运行预配置的测试命令（白名单：pytest / npm test / go test 等）。"
        "只读语义——不改动代码，仅收集测试结果。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "string", "description": "项目 UUID"},
            "command_key": {
                "type": "string",
                "description": "测试命令键，例如 'pytest'、'npm'、'go'。必须存在于白名单中。",
            },
        },
        "required": ["project_id", "command_key"],
    },
    run=lambda svc, args: _run_tests_impl(svc, args["project_id"], args["command_key"]),
)


CODE_READ_TOOLS: list[AgentTool] = [
    read_file,
    list_directory,
    search_code,
    get_git_status,
    get_diff,
    run_tests,
]
