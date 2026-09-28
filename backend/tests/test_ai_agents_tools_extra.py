"""Extra tests for the agent code tools (ADR-0001 Branch A).

Covers ``code_tools`` read primitives, ``open_pr``, ``drive_coding_agent``
and ``review_diff``. All git/subprocess calls are monkeypatched in the
module namespace under test; no real network or child processes.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio

import app.ai.agents.code_tools as code_tools_mod
import app.ai.agents.drive_coding_agent as drive_mod
import app.ai.agents.open_pr as open_pr_mod
import app.ai.agents.review_diff as review_mod
from app.ai.agents.code_tools import (
    _ensure_within,
    _get_diff_impl,
    _get_git_status_impl,
    _git,
    _list_directory_impl,
    _read_file_impl,
    _resolve_project_workspace,
    _run_tests_impl,
    _search_code_impl,
)
from app.ai.agents.errors import SANDBOX_CLONE_FAILED, AgentError
from app.ai.agents.findings import Finding
from app.ai.providers.base import AIProvider
from app.ai.service import AIService
from app.code_agent.service import CodeAgentError, CodeAgentService
from app.models.repository import Repository

PID = "11111111-1111-1111-1111-111111111111"


class _NoopProvider(AIProvider):
    async def chat_completion(self, messages, **kwargs) -> str:
        return "{}"

    async def stream_completion(self, messages, **kwargs):
        yield ""


class _RecordingProvider(AIProvider):
    def __init__(self, reply: str):
        self._reply = reply
        self.seen: list = []

    async def chat_completion(self, messages, **kwargs) -> str:
        self.seen.append(list(messages))
        return self._reply

    async def stream_completion(self, messages, **kwargs):
        yield ""


class _FakeProc:
    """Deterministic asyncio subprocess stand-in."""

    def __init__(self, out: bytes = b"", err: bytes = b"", returncode: int = 0):
        self.returncode = returncode
        self._out = out
        self._err = err
        self.killed = False
        self.communicate_calls = 0

    async def communicate(self):
        self.communicate_calls += 1
        return self._out, self._err

    def kill(self):
        self.killed = True


@pytest_asyncio.fixture
async def svc(db_session, seed_user) -> AIService:
    return AIService(provider=_NoopProvider(), db=db_session, current_user=seed_user)


@pytest.fixture
def resolved_workspace(tmp_path: Path, monkeypatch) -> Path:
    """Patch the resolver in code_tools' own namespace."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.txt").write_text("alpha", encoding="utf-8")
    (tmp_path / ".git").mkdir()

    async def _fake_resolve(svc, project_id):
        return tmp_path

    monkeypatch.setattr(code_tools_mod, "_resolve_project_workspace", _fake_resolve)
    return tmp_path


def _patch_git(monkeypatch, module, handler):
    async def _fake_git(args, cwd):
        return handler(list(args), cwd)

    monkeypatch.setattr(module, "_git", _fake_git)
    return _fake_git


# ---------------------------------------------------------------------------
# _resolve_project_workspace
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resolve_workspace_requires_db():
    svc_no_db = AIService(provider=_NoopProvider())
    with pytest.raises(CodeAgentError):
        await _resolve_project_workspace(svc_no_db, PID)


@pytest.mark.asyncio
async def test_resolve_workspace_without_repo_row(svc, seed_project):
    with pytest.raises(CodeAgentError) as exc_info:
        await _resolve_project_workspace(svc, str(seed_project.id))
    assert "没有关联的仓库" in str(exc_info.value)


@pytest.mark.asyncio
async def test_resolve_workspace_success_caches(svc, seed_project, tmp_path, monkeypatch):
    svc.db.add(Repository(
        project_id=seed_project.id, name="r", url="https://example.com/r.git",
    ))
    await svc.db.flush()

    calls = []

    async def _fake_prepare(self, repo):
        calls.append(repo.id)
        return tmp_path

    monkeypatch.setattr(CodeAgentService, "_prepare_workspace", _fake_prepare)

    ws1 = await _resolve_project_workspace(svc, str(seed_project.id))
    ws2 = await _resolve_project_workspace(svc, str(seed_project.id))
    assert ws1 == tmp_path
    assert ws2 == tmp_path
    assert calls == [calls[0]]  # prepared once, second call hit the cache
    cache = getattr(svc, code_tools_mod._WORKSPACE_ATTR)
    assert cache[("ws", str(seed_project.id))] == tmp_path


@pytest.mark.asyncio
async def test_resolve_workspace_clone_failure_wrapped_as_agent_error(
    svc, seed_project, monkeypatch
):
    svc.db.add(Repository(
        project_id=seed_project.id, name="r", url="https://example.com/r.git",
    ))
    await svc.db.flush()

    async def _broken_prepare(self, repo):
        raise CodeAgentError("git clone exploded")

    monkeypatch.setattr(CodeAgentService, "_prepare_workspace", _broken_prepare)

    with pytest.raises(AgentError) as exc_info:
        await _resolve_project_workspace(svc, str(seed_project.id))
    assert exc_info.value.code == SANDBOX_CLONE_FAILED
    assert "沙箱工作区准备失败" in exc_info.value.user_message
    assert isinstance(exc_info.value.__cause__, CodeAgentError)


# ---------------------------------------------------------------------------
# _ensure_within / _git
# ---------------------------------------------------------------------------


def test_ensure_within_boundaries(tmp_path):
    assert _ensure_within(tmp_path, "src/a.txt") == (tmp_path / "src/a.txt").resolve()
    assert _ensure_within(tmp_path, "") == tmp_path.resolve()
    assert _ensure_within(tmp_path, "../escape.txt") is None
    assert _ensure_within(tmp_path, "src/../../escape") is None


@pytest.mark.asyncio
async def test_git_helper_wraps_subprocess(monkeypatch):
    captured = {}
    proc = _FakeProc(out=b"output", err=b"errs", returncode=0)

    async def _fake_exec(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    rc, out, err = await _git(["status", "--porcelain"], cwd="/tmp/ws")
    assert (rc, out, err) == (0, "output", "errs")
    assert captured["args"][0] == "git"
    assert captured["args"][1:] == ("status", "--porcelain")
    assert captured["kwargs"]["cwd"] == "/tmp/ws"


# ---------------------------------------------------------------------------
# read_file / list_directory
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_read_file_success(svc, resolved_workspace):
    result = await _read_file_impl(svc, PID, "src/a.txt")
    assert result == {"path": "src/a.txt", "content": "alpha", "size": 5}


@pytest.mark.asyncio
async def test_read_file_path_escape(svc, resolved_workspace):
    result = await _read_file_impl(svc, PID, "../../etc/passwd")
    assert "error" in result and "越界" in result["error"]


@pytest.mark.asyncio
async def test_read_file_missing(svc, resolved_workspace):
    result = await _read_file_impl(svc, PID, "nope.txt")
    assert "不存在" in result["error"]


@pytest.mark.asyncio
async def test_read_file_read_failure(svc, resolved_workspace, monkeypatch):
    def _boom(self, *args, **kwargs):
        raise OSError("disk on fire")

    monkeypatch.setattr(code_tools_mod._Path, "read_text", _boom)
    result = await _read_file_impl(svc, PID, "src/a.txt")
    assert "读取失败" in result["error"]


@pytest.mark.asyncio
async def test_list_directory_root_skips_git(svc, resolved_workspace):
    result = await _list_directory_impl(svc, PID, "")
    assert result["path"] == "."
    names = [e["name"] for e in result["entries"]]
    assert names == ["src"]  # .git filtered out
    assert result["entries"][0]["type"] == "dir"

    sub = await _list_directory_impl(svc, PID, "src")
    assert sub["entries"][0]["name"] == "a.txt"
    assert sub["entries"][0]["type"] == "file"
    assert sub["entries"][0]["size"] == len("alpha")


@pytest.mark.asyncio
async def test_list_directory_escape_and_missing(svc, resolved_workspace):
    escape = await _list_directory_impl(svc, PID, "../outside")
    assert "越界" in escape["error"]
    missing = await _list_directory_impl(svc, PID, "no-such-dir")
    assert "不存在" in missing["error"]


# ---------------------------------------------------------------------------
# search_code / git status / diff (all with a fake _git)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_code_parses_lines_and_caps(svc, resolved_workspace, monkeypatch):
    seen = []

    def handler(args, cwd):
        seen.append(args)
        out = (
            "src/a.py:10:def foo():\n"
            "src/a.py:11:    return 1\n"
            "weird-line-without-colon-parts\n"
            "src/b.py:only-two-parts\n"
        )
        return 0, out, ""

    _patch_git(monkeypatch, code_tools_mod, handler)
    result = await _search_code_impl(svc, PID, "foo", max_results=2)
    assert seen[0][:2] == ["grep", "-n"]
    assert result["match_count"] == 2
    assert result["matches"][0] == {"path": "src/a.py", "line": 10, "content": "def foo():"}
    assert result["matches"][1]["line"] == 11

    unlimited = await _search_code_impl(svc, PID, "foo", max_results=50)
    # 3-part lines + the 2-part line; the part-less line is skipped.
    assert unlimited["match_count"] == 3
    assert unlimited["matches"][2] == {
        "path": "src/b.py", "line": 0, "content": "only-two-parts",
    }


@pytest.mark.asyncio
async def test_get_git_status_impl(svc, resolved_workspace, monkeypatch):
    _patch_git(monkeypatch, code_tools_mod, lambda args, cwd: (0, " M x.py\n\n?? y.py\n", ""))
    result = await _get_git_status_impl(svc, PID)
    assert result == {"changed_files": [" M x.py", "?? y.py"], "clean": False}

    _patch_git(monkeypatch, code_tools_mod, lambda args, cwd: (0, "", ""))
    clean = await _get_git_status_impl(svc, PID)
    assert clean == {"changed_files": [], "clean": True}


@pytest.mark.asyncio
async def test_get_diff_impl_staged_flag(svc, resolved_workspace, monkeypatch):
    seen = []

    def handler(args, cwd):
        seen.append(args)
        return 0, "diff-output", ""

    _patch_git(monkeypatch, code_tools_mod, handler)
    result = await _get_diff_impl(svc, PID, staged=True)
    assert result == {"staged": True, "diff": "diff-output", "empty": False}
    assert "--cached" in seen[0]

    _patch_git(monkeypatch, code_tools_mod, lambda args, cwd: (0, "  \n", ""))
    empty = await _get_diff_impl(svc, PID, staged=False)
    assert empty["empty"] is True


# ---------------------------------------------------------------------------
# run_tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_tests_unsupported_command(svc):
    result = await _run_tests_impl(svc, PID, "rm-rf")
    assert "不支持" in result["error"]
    assert set(result["allowed"]) == {"pytest", "npm", "go"}


@pytest.mark.asyncio
async def test_run_tests_success(svc, resolved_workspace, monkeypatch):
    proc = _FakeProc(out=b"all passed", err=b"warn", returncode=0)
    captured = {}

    async def _fake_exec(*args, **kwargs):
        captured["argv"] = args
        captured["cwd"] = kwargs.get("cwd")
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    result = await _run_tests_impl(svc, PID, "pytest")
    assert result["passed"] is True
    assert result["exit_code"] == 0
    assert result["stdout"] == "all passed"
    assert result["stderr"] == "warn"
    assert captured["argv"][:3] == ("python", "-m", "pytest")
    assert captured["cwd"] == str(resolved_workspace)


@pytest.mark.asyncio
async def test_run_tests_timeout_kills_process(svc, resolved_workspace, monkeypatch):
    proc = _FakeProc()
    proc_killed = []
    proc.kill = lambda: proc_killed.append(True)

    # First communicate() hands back an unresolvable future (simulating a
    # hang); the retry after kill() resolves immediately.
    def communicate():
        proc.communicate_calls += 1
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        if proc.communicate_calls > 1:
            fut.set_result((b"", b""))
        return fut

    proc.communicate = communicate

    async def _fake_exec(*args, **kwargs):
        return proc

    async def _instant_timeout(fut, timeout):
        raise asyncio.TimeoutError()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    monkeypatch.setattr(asyncio, "wait_for", _instant_timeout)

    result = await _run_tests_impl(svc, PID, "go")
    assert result == {"command_key": "go", "timed_out": True, "timeout_seconds": 600}
    assert proc_killed == [True]


# ---------------------------------------------------------------------------
# open_pr
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_open_pr_requires_db_and_user(tmp_path):
    svc_bare = AIService(provider=_NoopProvider())

    async def _fake_resolve(s, pid):
        return tmp_path

    async def _fake_git(args, cwd):
        return 0, "", ""

    # svc.db missing -> CodeAgentError before any git work.
    import app.ai.agents.open_pr as op
    orig_resolve, orig_git = op._resolve_project_workspace, op._git
    op._resolve_project_workspace, op._git = _fake_resolve, _fake_git
    try:
        with pytest.raises(CodeAgentError):
            await op.open_pr.run(svc_bare, {"project_id": PID, "title": "t"})
    finally:
        op._resolve_project_workspace, op._git = orig_resolve, orig_git


def _open_pr_git_handler(status_out, diff_out, commit_rc=0, commit_err=""):
    def handler(args, cwd):
        if args[:2] == ["status", "--porcelain"]:
            return 0, status_out, ""
        if args[:2] == ["diff", "--no-color"]:
            return 0, diff_out, ""
        if args[:2] == ["checkout", "-b"]:
            return 0, "", ""
        if args[:2] == ["add", "-A"]:
            return 0, "", ""
        if args[:1] == ["commit"]:
            return commit_rc, "", commit_err
        if args[:2] == ["rev-parse", "HEAD"]:
            return 0, "deadbeefcafe\n", ""
        return 0, "", ""

    return handler


@pytest.mark.asyncio
async def test_open_pr_no_changes(svc, monkeypatch):
    async def _fake_resolve(s, pid):
        return Path("/tmp/ws-openpr")

    monkeypatch.setattr(open_pr_mod, "_resolve_project_workspace", _fake_resolve)
    _patch_git(monkeypatch, open_pr_mod, lambda args, cwd: (0, "", ""))

    result = await open_pr_mod.open_pr.run(
        svc, {"project_id": PID, "title": "t"}
    )
    assert "无改动" in result["error"]
    assert result["workspace_path"] == "/tmp/ws-openpr"


@pytest.mark.asyncio
async def test_open_pr_commit_failure(svc, monkeypatch):
    async def _fake_resolve(s, pid):
        return Path("/tmp/ws-openpr2")

    monkeypatch.setattr(open_pr_mod, "_resolve_project_workspace", _fake_resolve)
    _patch_git(
        monkeypatch,
        open_pr_mod,
        _open_pr_git_handler(" M a.py\n", "diff", commit_rc=1, commit_err="nothing to commit"),
    )
    result = await open_pr_mod.open_pr.run(svc, {"project_id": PID, "title": "t"})
    assert "提交失败" in result["error"]
    assert "nothing to commit" in result["error"]


@pytest.mark.asyncio
async def test_open_pr_success_creates_branch_and_commit(svc, monkeypatch):
    async def _fake_resolve(s, pid):
        return Path("/tmp/ws-openpr3")

    monkeypatch.setattr(open_pr_mod, "_resolve_project_workspace", _fake_resolve)
    calls: list = []

    def handler(args, cwd):
        calls.append(list(args))
        return _open_pr_git_handler(" M a.py\n?? b.py\n", "the-diff")(args, cwd)

    _patch_git(monkeypatch, open_pr_mod, handler)

    result = await open_pr_mod.open_pr.run(svc, {
        "project_id": PID,
        "title": "feat: add",
        "body": "details here",
        "coding_agent_run_id": "car-1",
    })
    assert result["action"] == "open_pr"
    assert result["branch"].startswith("agent-pr/")
    assert result["head_revision"] == "deadbeefcafe"
    assert result["changed_files"] == [" M a.py", "?? b.py"]
    assert result["diff"] == "the-diff"
    assert result["coding_agent_run_id"] == "car-1"
    assert "Slice" in result["note"]
    # Commit message combined title + body.
    commit_call = next(c for c in calls if c[0] == "commit")
    assert commit_call[-1] == "feat: add\n\ndetails here"


# ---------------------------------------------------------------------------
# review_diff
# ---------------------------------------------------------------------------


def _review_git_handler(diff_out: str, status_out: str = " M a.py\n"):
    def handler(args, cwd):
        if args[:2] == ["diff", "--no-color"]:
            return 0, diff_out, ""
        if args[:2] == ["status", "--porcelain"]:
            return 0, status_out, ""
        return 0, "", ""

    return handler


def _patch_snapshot(monkeypatch, files):
    """Stub the P01 snapshot seam for review tests."""
    from app.ai.agents import change_snapshot as cs

    async def fake_capture(workspace, base_revision=None, **kwargs):
        return cs.ChangeSnapshot(
            base_revision=base_revision,
            head_revision="head",
            files=[
                cs.SnapshotFile(
                    path=f.path, change=f.change, binary=False,
                    sha256="d" * 64, display_text=f.display,
                )
                for f in files
            ],
        )

    monkeypatch.setattr(review_mod, "capture_change_snapshot", fake_capture)

    async def fake_added_diff(_workspace, _snapshot):
        return ""

    monkeypatch.setattr(review_mod, "_snapshot_added_diff", fake_added_diff)


class _SnapFile:
    def __init__(self, path, change, display):
        self.path = path
        self.change = change
        self.display = display


@pytest.mark.asyncio
async def test_review_empty_diff_returns_empty(svc, monkeypatch):
    async def _fake_resolve(s, pid):
        return Path("/tmp/ws-review")

    monkeypatch.setattr(review_mod, "_resolve_project_workspace", _fake_resolve)
    _patch_snapshot(monkeypatch, [])

    findings = await review_mod.run_independent_review(
        svc, project_id=PID, title="t"
    )
    assert findings == []


@pytest.mark.asyncio
async def test_review_without_provider_fails_open(monkeypatch):
    async def _fake_resolve(s, pid):
        return Path("/tmp/ws-review2")

    monkeypatch.setattr(review_mod, "_resolve_project_workspace", _fake_resolve)
    _patch_snapshot(monkeypatch, [_SnapFile("a.py", "modified", "+change")])

    svc_no_provider = SimpleNamespace()  # no .provider attribute at all
    findings = await review_mod.run_independent_review(
        svc_no_provider, project_id=PID, title="t"
    )
    assert len(findings) == 1
    assert findings[0].action == "ask-user"
    assert "未配置" in findings[0].description


@pytest.mark.asyncio
async def test_review_llm_failure_fails_open(svc, monkeypatch):
    async def _fake_resolve(s, pid):
        return Path("/tmp/ws-review3")

    monkeypatch.setattr(review_mod, "_resolve_project_workspace", _fake_resolve)
    _patch_snapshot(monkeypatch, [_SnapFile("a.py", "modified", "+change")])

    class _ExplodingProvider(AIProvider):
        async def chat_completion(self, messages, **kwargs) -> str:
            raise RuntimeError("LLM down")

        async def stream_completion(self, messages, **kwargs):
            yield ""

    svc.provider = _ExplodingProvider()
    findings = await review_mod.run_independent_review(
        svc, project_id=PID, title="t"
    )
    assert len(findings) == 1
    assert "不完整" in findings[0].description
    assert findings.review_status == "incomplete"


@pytest.mark.asyncio
async def test_review_success_builds_independent_messages(svc, monkeypatch):
    async def _fake_resolve(s, pid):
        return Path("/tmp/ws-review4")

    monkeypatch.setattr(review_mod, "_resolve_project_workspace", _fake_resolve)
    _patch_snapshot(monkeypatch, [
        _SnapFile("a.py", "modified", "+new line"),
        _SnapFile("b.py", "added", "new file"),
    ])

    reply = json.dumps({
        "findings": [
            {"severity": "warning", "file": "a.py", "line": 2, "description": "注意"}
        ]
    })
    provider = _RecordingProvider(reply)
    svc.provider = provider

    findings = await review_mod.run_independent_review(
        svc, project_id=PID, title="变更标题", body="变更说明"
    )
    assert len(findings) == 1
    assert isinstance(findings[0], Finding)
    assert findings[0].severity == "warning"

    messages = provider.seen[0]
    system_msg, user_msg = messages[0]["content"], messages[1]["content"]
    assert "独立审查者" in system_msg
    assert "变更标题" in user_msg
    assert "变更说明" in user_msg
    assert "+new line" in user_msg
    assert "a.py" in user_msg
    assert "b.py" in user_msg
    # Independence: only 2 messages (fresh system+user), no prior transcript.
    assert len(messages) == 2


# ---------------------------------------------------------------------------
# drive_coding_agent
# ---------------------------------------------------------------------------


class _AgentCfg(SimpleNamespace):
    pass


@pytest.mark.asyncio
async def test_drive_requires_db_and_user():
    svc_bare = AIService(provider=_NoopProvider())
    with pytest.raises(CodeAgentError):
        await drive_mod._drive_impl(svc_bare, PID, "do it")


@pytest.mark.asyncio
async def test_drive_missing_repo_row(svc, monkeypatch):
    async def _fake_resolve(s, pid):
        return Path("/tmp/ws-drive")

    monkeypatch.setattr(drive_mod, "_resolve_project_workspace", _fake_resolve)
    with pytest.raises(CodeAgentError) as exc_info:
        await drive_mod._drive_impl(svc, PID, "do it")
    assert "没有关联的仓库" in str(exc_info.value)


@pytest_asyncio.fixture
async def drive_env(svc, seed_project, monkeypatch, tmp_path):
    """Repo row + patched resolver + patched CodeAgentService internals."""
    repo = Repository(
        project_id=seed_project.id, name="r", url="https://example.com/r.git",
    )
    svc.db.add(repo)
    await svc.db.flush()

    async def _fake_resolve(s, pid):
        return tmp_path

    monkeypatch.setattr(drive_mod, "_resolve_project_workspace", _fake_resolve)
    monkeypatch.setattr(
        CodeAgentService, "_git_rev", lambda self, ws: _async_const("base-rev-1")
    )
    return SimpleNamespace(repo=repo, workspace=tmp_path, project=seed_project)


def _async_const(value):
    async def _inner(*args, **kwargs):
        return value

    return _inner()


@pytest.mark.asyncio
async def test_drive_disabled_agent_raises(svc, drive_env, monkeypatch):
    monkeypatch.setattr(
        CodeAgentService,
        "_resolve_agent",
        lambda self, name: _AgentCfg(name="claude", enabled=False),
    )
    with pytest.raises(CodeAgentError) as exc_info:
        await drive_mod._drive_impl(svc, str(drive_env.project.id), "task")
    assert "已被禁用" in str(exc_info.value)


@pytest.mark.asyncio
async def test_drive_success_returns_run_summary(svc, drive_env, monkeypatch):
    from app.models.coding_agent_run import CodingAgentRun

    monkeypatch.setattr(
        CodeAgentService,
        "_resolve_agent",
        lambda self, name: _AgentCfg(name="stub-agent", enabled=True),
    )
    recorded = {}

    async def _fake_execute(self, run_id, agent_cfg, prompt, workspace, timeout):
        recorded["timeout"] = timeout
        recorded["workspace"] = workspace
        run = await self.db.get(CodingAgentRun, run_id)
        run.status = "completed"
        run.summary = "实现了功能"
        run.diff = "+added"
        run.changed_files = json.dumps(["new.py"])
        # The real _execute commits in its own session; inline refresh
        # only sees terminal state if this lands.
        await self.db.commit()

    monkeypatch.setattr(CodeAgentService, "_execute", _fake_execute)

    result = await drive_mod._drive_impl(
        svc, str(drive_env.project.id), "实现功能", timeout_seconds=42,
    )
    assert result["status"] == "completed"
    assert result["summary"] == "实现了功能"
    assert result["diff"] == "+added"
    assert result["changed_files"] == ["new.py"]
    assert result["workspace_path"] == str(drive_env.workspace)
    assert recorded["timeout"] == 42
    assert recorded["workspace"] == str(drive_env.workspace)

    # The CodingAgentRun row was committed with base revision + agent name.
    import uuid as _uuid
    run_uuid = _uuid.UUID(result["coding_agent_run_id"])
    refreshed = await svc.db.get(CodingAgentRun, run_uuid)
    assert refreshed.agent_name == "stub-agent"
    assert refreshed.base_revision == "base-rev-1"

    # Live-run registry was cleaned up.
    from app.code_agent.service import _LIVE_RUNS
    assert run_uuid not in _LIVE_RUNS


@pytest.mark.asyncio
async def test_drive_default_timeout_and_lost_row(svc, drive_env, monkeypatch):
    from app.models.coding_agent_run import CodingAgentRun

    monkeypatch.setattr(
        CodeAgentService,
        "_resolve_agent",
        lambda self, name: _AgentCfg(name="stub-agent", enabled=True),
    )

    async def _delete_execute(self, run_id, agent_cfg, prompt, workspace, timeout):
        recorded["timeout"] = timeout
        run = await self.db.get(CodingAgentRun, run_id)
        await self.db.delete(run)

    recorded: dict = {}
    monkeypatch.setattr(CodeAgentService, "_execute", _delete_execute)

    result = await drive_mod._drive_impl(svc, str(drive_env.project.id), "task")
    assert result == {"error": "coding agent 运行记录丢失"}
    # Default timeout came from settings.
    from app.core.config import get_settings
    assert recorded["timeout"] == get_settings().code_agent.default_timeout_seconds


# --- P04: reviews bound to persisted snapshots --------------------------------


@pytest.mark.asyncio
async def test_review_failure_persists_incomplete_record(db_session, svc, monkeypatch):
    """LLM 失败产生结构化 failed 记录，而不是空 findings 冒充零问题。"""
    async def _fake_resolve(s, pid):
        return Path("/tmp/ws-review-fail")

    monkeypatch.setattr(review_mod, "_resolve_project_workspace", _fake_resolve)
    _patch_snapshot(monkeypatch, [_SnapFile("a.py", "modified", "+change")])

    class _ExplodingProvider(AIProvider):
        async def chat_completion(self, messages, **kwargs):
            raise RuntimeError("LLM down")

        async def stream_completion(self, messages, **kwargs):
            yield ""

    svc.provider = _ExplodingProvider()
    findings = await review_mod.run_independent_review(svc, project_id=PID, title="t")
    assert len(findings) == 1
    assert "不完整" in findings[0].description

    from sqlalchemy import select as _select

    from app.models.agent_run import ReviewRecord

    records = (
        await db_session.execute(_select(ReviewRecord))
    ).scalars().all()
    assert len(records) == 1
    assert records[0].review_status == "incomplete"
    assert records[0].covered_files == ["a.py"]


@pytest.mark.asyncio
async def test_clean_review_records_completed_with_snapshot_ref(db_session, svc, monkeypatch):
    """可解析的零 findings 是真实通过：completed 记录 + findings 绑定快照。"""
    reply = json.dumps({"findings": []})
    async def _fake_resolve(s, pid):
        return Path("/tmp/ws-review-clean")

    monkeypatch.setattr(review_mod, "_resolve_project_workspace", _fake_resolve)
    _patch_snapshot(monkeypatch, [
        _SnapFile("a.py", "modified", "+new line"),
        _SnapFile("b.py", "added", "new file"),
    ])
    svc.provider = _RecordingProvider(reply)

    findings = await review_mod.run_independent_review(
        svc, project_id=PID, title="t"
    )
    assert findings == []

    from sqlalchemy import select as _select

    from app.models.agent_run import ReviewRecord

    records = (
        await db_session.execute(_select(ReviewRecord))
    ).scalars().all()
    assert len(records) == 1
    assert records[0].review_status == "completed"
    assert sorted(records[0].covered_files) == ["a.py", "b.py"]
    assert records[0].snapshot_ref.startswith("snapshot:")


@pytest.mark.asyncio
@pytest.mark.ai_native_review
async def test_review_segment_omissions_never_claim_full_coverage(svc, monkeypatch):
    async def _fake_resolve(_svc, _project_id):
        return Path("/tmp/ws-review-segments")

    monkeypatch.setattr(review_mod, "_resolve_project_workspace", _fake_resolve)
    _patch_snapshot(monkeypatch, [
        _SnapFile("a.py", "modified", "a" * 9_000),
        _SnapFile("b.py", "modified", "b" * 9_000),
    ])
    svc.provider = _RecordingProvider('{"findings": []}')

    outcome = await review_mod.run_independent_review(
        svc, project_id=PID, title="large change",
    )

    assert outcome.review_status == "partial"
    assert outcome.coverage_status == "partial"
    assert outcome.covered_files == ["a.py"]
    assert outcome.omitted_files == [{
        "path": "b.py", "reason": "review_segment_not_submitted",
    }]
    assert outcome.auto_approvable is False


@pytest.mark.asyncio
@pytest.mark.ai_native_review
@pytest.mark.parametrize("response", ["", '{"other": []}', '{"findings": "oops"}'])
async def test_review_empty_or_missing_findings_output_is_incomplete(
    svc, monkeypatch, response,
):
    async def _fake_resolve(_svc, _project_id):
        return Path("/tmp/ws-review-invalid-output")

    monkeypatch.setattr(review_mod, "_resolve_project_workspace", _fake_resolve)
    _patch_snapshot(monkeypatch, [_SnapFile("a.py", "modified", "+change")])
    svc.provider = _RecordingProvider(response)

    outcome = await review_mod.run_independent_review(
        svc, project_id=PID, title="invalid response",
    )

    assert outcome.review_status == "incomplete"
    assert outcome.coverage_status == "complete"
    assert outcome.auto_approvable is False
    assert any("不完整" in finding.description for finding in outcome)
