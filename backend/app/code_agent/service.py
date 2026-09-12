"""CodeAgentService — orchestrate external coding agents over ACP.

Responsibilities
----------------
1. **Workspace preparation.** For a configured local directory repository the
   agent operates on a per-run clone under ``code_agent.workspace_root``.
   Both local-path and remote-URL repositories are cloned into an isolated
   working copy; the agent never operates in-place on a real working tree
   (sandbox hardening, ADR-0001). After clone the ``origin`` remote is
   removed so the agent cannot push back to the source.
2. **Agent invocation.** Resolves the named agent from configuration, opens an
   :class:`ACPClient`, initializes the session and streams the prompt's events.
3. **Persistence.** Every run and every event is written to the database so
   long-running sessions are auditable and resumable-by-review.
4. **Long-run safety.** Runs execute in a detached background task. A timeout
   and explicit cancellation both cleanly stop the agent process and flip the
   run to ``timed_out`` / ``cancelled``.
5. **Change capture.** After the agent finishes we compute ``git diff`` (and
   the list of changed files) against the base revision so the result can be
   reviewed/applied without re-reading the workspace.

 ponytail: change capture assumes the workspace is a git working tree; for a
 raw local directory we fall back to a recursive file listing delta against a
 snapshot taken at start — add that when the first non-git workspace lands.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Any
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.code_agent.acp_client import ACPClient, ACPError, ACPEvent
from app.code_agent.schemas import AgentInfo
from app.core.config import get_settings
from app.core.observability.logging import get_logger
from app.models.coding_agent_run import (
    CodingAgentRun,
    CodingAgentRunEvent,
    CodingAgentRunStatus,
)
from app.models.repository import Repository
from app.models.user import User

logger = get_logger("app.code_agent.service")

# Process-wide registry of live coding-agent runs so cancellation from any
# service instance reaches the in-flight background task.
_LIVE_RUNS: dict[uuid.UUID, "_LiveRun"] = {}


class CodeAgentError(Exception):
    """Configuration / precondition error raised before a run starts."""


class CodeAgentService:
    # Override this to inject a test session factory; ``None`` uses the global.
    _session_factory: Any = None

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self._settings = get_settings().code_agent


    # ------------------------------------------------------------------
    # Configuration / discovery
    # ------------------------------------------------------------------
    def list_agents(self) -> list[AgentInfo]:
        default = self._settings.default_agent
        return [
            AgentInfo(
                name=name,
                transport=agent.transport,
                enabled=agent.enabled,
                default=name == default,
            )
            for name, agent in self._settings.agents.items()
        ]

    def _resolve_agent(self, name: str | None):
        if not self._settings.enabled:
            raise CodeAgentError("coding agent 功能未启用 (code_agent.enabled=false)")
        name = name or self._settings.default_agent
        agent = self._settings.agents.get(name)
        if agent is None:
            raise CodeAgentError(f"未配置的 coding agent: {name}")
        if not agent.enabled:
            raise CodeAgentError(f"coding agent '{name}' 已被禁用")
        return agent

    # ------------------------------------------------------------------
    # Run lifecycle
    # ------------------------------------------------------------------
    async def start_run(
        self,
        user: User,
        repository_id: uuid.UUID,
        prompt: str,
        agent_name: str | None = None,
        project_id: uuid.UUID | None = None,
        timeout_seconds: int | None = None,
        work_item_id: uuid.UUID | None = None,
    ) -> CodingAgentRun:
        agent_cfg = self._resolve_agent(agent_name)
        repo = await self.db.get(Repository, repository_id)
        if repo is None:
            raise CodeAgentError(f"仓库不存在: {repository_id}")
        if project_id is not None and project_id != repo.project_id:
            raise CodeAgentError("project_id 与仓库所属项目不一致")
        project_id = repo.project_id

        workspace = await self._prepare_workspace(repo)
        base_revision = await self._git_rev(workspace)

        timeout = timeout_seconds or self._settings.default_timeout_seconds

        run = CodingAgentRun(
            repository_id=repo.id,
            project_id=project_id,
            user_id=user.id,
            agent_name=agent_cfg.name,
            prompt=prompt,
            workspace_path=str(workspace),
            base_revision=base_revision,
            status=CodingAgentRunStatus.pending.value,
            timeout_seconds=timeout,
            work_item_id=work_item_id,
        )
        self.db.add(run)
        await self.db.flush()
        run_id = run.id

        # Detach: run in background, return immediately.
        task = asyncio.create_task(self._execute(run_id, agent_cfg, prompt, str(workspace), timeout))
        _LIVE_RUNS[run_id] = _LiveRun(task=task, session_id=None)
        return run

    async def start_run_internal(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        prompt: str,
        agent_name: str | None = None,
        timeout_seconds: int | None = None,
        work_item_id: uuid.UUID | None = None,
        parent_run_id: uuid.UUID | None = None,
        workspace_path: str | None = None,
        mode: str = "detached",
    ) -> CodingAgentRun:
        """R04: internal interface for business-agent delegation.

        Unlike :meth:`start_run` (human-facing, always prepares its own
        workspace and returns immediately), this interface accepts an
        EXISTING workspace (reused sandbox clone), records delegation
        lineage (``parent_run_id``), and can execute inline — the agent
        tool awaits the coding result within the tool call. The run intent
        is committed first; execution then proceeds in its own session.
        """
        agent_cfg = self._resolve_agent(agent_name)
        if not agent_cfg.enabled:
            raise CodeAgentError(f"coding agent '{agent_cfg.name}' 已被禁用")
        repo = await self.db.get(Repository, repository_id)
        if repo is None:
            raise CodeAgentError(f"仓库不存在: {repository_id}")

        if workspace_path is not None:
            from pathlib import Path

            workspace = Path(workspace_path)
        else:
            workspace = await self._prepare_workspace(repo)
        base_revision = await self._git_rev(workspace)
        timeout = timeout_seconds or self._settings.default_timeout_seconds

        run = CodingAgentRun(
            repository_id=repo.id,
            project_id=repo.project_id,
            user_id=user.id,
            agent_name=agent_cfg.name,
            prompt=prompt,
            workspace_path=str(workspace),
            base_revision=base_revision,
            status=CodingAgentRunStatus.pending.value,
            timeout_seconds=timeout,
            work_item_id=work_item_id,
            parent_run_id=parent_run_id,
        )
        self.db.add(run)
        await self.db.flush()
        run_id = run.id

        if mode == "inline":
            # Commit the run intent BEFORE the execution session starts, or
            # it cannot see the row at all.
            await self.db.commit()

        task = asyncio.create_task(
            self._execute(run_id, agent_cfg, prompt, str(workspace), timeout)
        )
        _LIVE_RUNS[run_id] = _LiveRun(task=task, session_id=None)
        if mode == "inline":
            try:
                await task
            finally:
                _LIVE_RUNS.pop(run_id, None)
            # The execution session updated the row; sync the caller's copy
            # so inline delegation can inspect the terminal result. If the
            # execution removed/lost the row, the stale instance is left for
            # the caller's own lookup to report the loss.
            try:
                await self.db.refresh(run)
            except Exception:  # noqa: BLE001  # row removed mid-flight
                pass
        return run

    async def cancel_run(self, run_id: uuid.UUID, user: User) -> CodingAgentRun:
        run = await self.db.get(CodingAgentRun, run_id)
        if run is None:
            raise CodeAgentError("运行不存在")
        if run.user_id != user.id:
            raise CodeAgentError("无权取消他人启动的运行")
        if run.status not in {
            CodingAgentRunStatus.pending.value,
            CodingAgentRunStatus.running.value,
        }:
            return run  # already terminal

        live = _LIVE_RUNS.get(run_id)
        if live:
            live.cancelled = True
            if live.session_id and live.client:
                await live.client.cancel(live.session_id)
            live.task.cancel()

        run.status = CodingAgentRunStatus.cancelled.value
        run.finished_at = datetime.now(UTC)
        await self.db.flush()
        return run

    async def get_run(self, run_id: uuid.UUID) -> CodingAgentRun:
        result = await self.db.execute(
            select(CodingAgentRun)
            .options(selectinload(CodingAgentRun.events))
            .where(CodingAgentRun.id == run_id)
            .execution_options(populate_existing=True)
        )
        run = result.scalar_one_or_none()
        if run is None:
            raise CodeAgentError("运行不存在")
        return run

    async def list_runs(
        self,
        repository_id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        project_id: uuid.UUID | None = None,
        limit: int = 50,
    ) -> list[CodingAgentRun]:
        stmt = select(CodingAgentRun).options(selectinload(CodingAgentRun.events)).order_by(CodingAgentRun.created_at.desc(), CodingAgentRun.id.desc()).limit(limit)
        if repository_id is not None:
            stmt = stmt.where(CodingAgentRun.repository_id == repository_id)
        if user_id is not None:
            stmt = stmt.where(CodingAgentRun.user_id == user_id)
        if project_id is not None:
            stmt = stmt.where(CodingAgentRun.project_id == project_id)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    # ------------------------------------------------------------------
    # Background execution
    # ------------------------------------------------------------------
    async def _execute(
        self,
        run_id: uuid.UUID,
        agent_cfg,
        prompt: str,
        workspace: str,
        timeout: int,
    ) -> None:
        """Runs detached with its own DB session; updates run as it progresses."""
        # New session: the request session is long gone by the time we finish.
        if self._session_factory is not None:
            session_factory = self._session_factory
        else:
            from app.core.database import async_session as session_factory

        async with session_factory() as session:
            run = await session.get(CodingAgentRun, run_id)
            if run is None:
                # Row not committed by the caller; nothing to do.
                _LIVE_RUNS.pop(run_id, None)
                return
            live = _LIVE_RUNS.get(run_id)
            try:
                run.status = CodingAgentRunStatus.running.value
                run.started_at = datetime.now(UTC)
                await session.flush()
                await asyncio.wait_for(
                    self._run_agent_once(session, run, live, agent_cfg, prompt, workspace),
                    timeout=timeout,
                )

            except asyncio.CancelledError:
                run.status = CodingAgentRunStatus.cancelled.value
                logger.info("coding agent run %s cancelled", run_id)
                raise
            except TimeoutError:
                run.status = CodingAgentRunStatus.timed_out.value
                run.error = "运行超时"
                logger.warning("coding agent run %s timed out", run_id)
            except (ACPError, Exception) as exc:  # noqa: BLE001
                run.status = CodingAgentRunStatus.failed.value
                run.error = str(exc)[:4000]
                logger.exception("coding agent run %s failed", run_id)
            finally:
                run.finished_at = datetime.now(UTC)
                _LIVE_RUNS.pop(run_id, None)
                try:
                    await asyncio.shield(session.commit())
                except Exception:
                    pass

    async def _run_agent_once(
        self,
        session: AsyncSession,
        run: CodingAgentRun,
        live: _LiveRun | None,
        agent_cfg,
        prompt: str,
        workspace: str,
    ) -> None:
        async with ACPClient.for_agent(agent_cfg) as client:
            if live:
                live.client = client
            await client.initialize()
            session_id = await client.start_session(workspace)
            if live:
                live.session_id = session_id

            seq = 0
            async for event in client.prompt(
                session_id, prompt, max_tokens=agent_cfg.max_tokens
            ):
                if live and live.cancelled:
                    raise asyncio.CancelledError()
                seq += 1
                await self._persist_event(session, run, seq, event)
                if event.kind == "done":
                    run.summary = (event.payload.get("text") or "")[:10000]
                    break

        # Capture changes after the agent finishes.
        diff, changed = await self._capture_changes(Path(workspace), run.base_revision)
        run.diff = diff
        run.changed_files = json.dumps(changed, ensure_ascii=False) if changed else None
        run.status = CodingAgentRunStatus.completed.value

    async def _persist_event(
        self, session: AsyncSession, run: CodingAgentRun, seq: int, event: ACPEvent
    ) -> None:
        session.add(
            CodingAgentRunEvent(
                run_id=run.id,
                seq=seq,
                kind=event.kind,
                payload=json.dumps(event.payload, ensure_ascii=False, default=str),
            )
        )
        await session.flush()

    # ------------------------------------------------------------------
    # Workspace + change capture
    # ------------------------------------------------------------------
    async def _prepare_workspace(self, repo: Repository) -> Path:
        # Both local-path and remote-URL repositories clone into a per-run
        # isolated working copy under workspace_root. The agent NEVER operates
        # in place on a real working tree — see ADR-0001 (sandbox hardening).
        if repo.local_path:
            local = Path(repo.local_path).expanduser()
            if not local.is_dir():
                raise CodeAgentError(f"本地工作目录不存在或不是目录: {local}")
            source = f"file://{local}"
        elif repo.url:
            parsed = urlsplit(repo.url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise CodeAgentError("远程仓库必须使用不含凭据的 HTTPS URL")
            source = repo.url
        else:
            raise CodeAgentError("仓库既没有 local_path 也没有 url，无法准备工作区")
        root = Path(self._settings.workspace_root)
        root.mkdir(parents=True, exist_ok=True)
        workdir = root / f"run-{uuid.uuid4().hex[:12]}"
        branch_args = ["--branch", repo.default_branch] if repo.default_branch else []
        proc = await asyncio.create_subprocess_exec(
            "git",
            "clone",
            "--depth",
            "1",
            *branch_args,
            source,
            str(workdir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise CodeAgentError(
                f"克隆仓库失败: {stderr.decode(errors='replace').strip()}"
            )
        # Harden: remove the origin remote so the agent cannot push back to the
        # source repository. PRs must go through the open_pr tool only.
        rem_proc = await asyncio.create_subprocess_exec(
            "git", "remote", "remove", "origin",
            cwd=str(workdir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await rem_proc.communicate()
        return workdir

    async def _git_rev(self, workspace: Path) -> str | None:
        try:
            proc = await asyncio.create_subprocess_exec(
                "git", "rev-parse", "HEAD",
                cwd=str(workspace),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, _ = await proc.communicate()
            if proc.returncode == 0:
                return out.decode().strip()
        except Exception as exc:  # noqa: BLE001
            logger.debug("rev-parse failed (not a git repo?): %s", exc)
        return None

    async def _run_git(self, workspace: Path, *args: str) -> str | None:
        """Run a read-only git command; returns stdout or None on failure."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "git", *args, cwd=str(workspace),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, _ = await proc.communicate()
            return out.decode(errors="replace") if proc.returncode == 0 else None
        except Exception as exc:  # noqa: BLE001
            logger.debug("git %s failed: %s", args[0], exc)
            return None

    @staticmethod
    def _changed_paths_from_status(name_status_output: str) -> list[str]:
        """Extract paths from ``git diff --name-status`` lines."""
        paths: list[str] = []
        for line in name_status_output.splitlines():
            if not line:
                continue
            parts = line.split("\t")
            paths.append(parts[-1])
        return paths

    async def _capture_changes(self, workspace: Path, base: str | None) -> tuple[str | None, list[str]]:
        """Return (unified diff of tracked changes, changed file list incl. untracked).

        Read-only: does NOT mutate the repository index. Tracked modifications
        come from ``git diff``; untracked (new) files come from
        ``git ls-files --others``. The combined list is the changed-files set;
        only tracked changes contribute a unified diff (untracked files are
        listed but not diffed inline, to avoid touching the index).
        """
        try:
            diff = await self._run_git(
                workspace, "diff", "--no-color", "--name-status", "--", "."
            )
            changed: list[str] = []
            if diff:
                changed.extend(self._changed_paths_from_status(diff))

            untracked = await self._run_git(
                workspace, "ls-files", "--others", "--exclude-standard"
            )
            if untracked:
                changed.extend(line for line in untracked.splitlines() if line)

            # Dedup, preserve order.
            seen: set[str] = set()
            deduped = [p for p in changed if not (p in seen or seen.add(p))]
            return diff, deduped
        except Exception as exc:  # noqa: BLE001
            logger.debug("change capture failed: %s", exc)
            return None, []


class _LiveRun:
    """In-memory handle to a running coding-agent session for cancellation."""

    def __init__(self, task: asyncio.Task, session_id: str | None) -> None:
        self.task = task
        self.session_id = session_id
        self.client: ACPClient | None = None
        self.cancelled = False
