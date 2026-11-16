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
import hashlib
import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.code_agent.acp_client import ACPClient, ACPError, ACPEvent
from app.code_agent.schemas import AgentInfo
from app.ai.agents.change_snapshot import ChangeSnapshot, capture_change_snapshot
from app.core.config import get_settings
from app.core.observability.logging import get_logger
from app.models.coding_agent_run import (
    CodingAgentRun,
    CodingAgentRunEvent,
    CodingAgentRunStatus,
)
from app.models.repository import Repository
from app.models.user import User
from app.models.execution_job import ExecutionAttempt, ExecutionJob, ExecutionJobAction
from app.models.ai_usage import AIUsageRecord

if TYPE_CHECKING:
    from app.execution.jobs import CancellationOutcome

logger = get_logger("app.code_agent.service")

# Process-wide registry of live coding-agent runs so cancellation from any
# service instance reaches the in-flight background task.
_LIVE_RUNS: dict[uuid.UUID, "_LiveRun"] = {}


class CodeAgentError(Exception):
    """Configuration / precondition error raised before a run starts."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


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
            agent = next((configured for configured in self._settings.agents.values()
                          if configured.name == name), None)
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
        operation_id: uuid.UUID | None = None,
    ) -> CodingAgentRun:
        await self._ensure_work_item_ready(work_item_id)
        agent_cfg = self._resolve_agent(agent_name)
        repo = await self.db.get(Repository, repository_id)
        if repo is None:
            raise CodeAgentError(f"仓库不存在: {repository_id}")
        if project_id is not None and project_id != repo.project_id:
            raise CodeAgentError("project_id 与仓库所属项目不一致")
        project_id = repo.project_id

        durable = get_settings().execution.job_dispatch
        if durable and project_id is None:
            raise CodeAgentError("持久编码任务必须关联项目")
        timeout = timeout_seconds or self._settings.default_timeout_seconds
        from app.core.execution_context import snapshot_execution_authorization

        authorization_snapshot = snapshot_execution_authorization(user.id)
        bundle_id, bundle_hash, bundle_created = await self._freeze_work_item_context(
            user=user,
            repo=repo,
            work_item_id=work_item_id,
            execution_budget={"timeout_seconds": timeout},
        )
        input_hash = self._coding_input_hash(
            repository_id=repo.id, project_id=project_id, user_id=user.id,
            work_item_id=work_item_id, prompt=prompt, agent_name=agent_cfg.name,
            timeout_seconds=timeout, context_bundle_hash=bundle_hash,
            authorization_snapshot=authorization_snapshot,
        )
        idempotency_key = (
            f"coding_op:{hashlib.sha256(f'{user.id}:{operation_id}'.encode()).hexdigest()}"
            if operation_id is not None else None
        )
        if durable and idempotency_key:
            existing_run = await self._reuse_coding_operation(
                input_hash=input_hash,
                idempotency_key=idempotency_key,
                bundle_id=bundle_id,
                bundle_created=bundle_created,
                input_mismatch="相同 operation_id 已用于不同的编码输入",
                missing_run="已有编码任务缺少运行关联",
            )
            if existing_run is not None:
                return existing_run

        workspace = await self._prepare_workspace(repo)
        base_revision = await self._git_rev(workspace)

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
            context_bundle_id=bundle_id,
            input_version=input_hash,
            authorization_snapshot=authorization_snapshot,
        )
        self.db.add(run)
        await self.db.flush()
        run_id = run.id
        from app.execution.events_stream import append_run_event

        await append_run_event(
            self.db, run_id=run_id, type="queued", payload={"status": run.status},
            attempt=1,
        )

        if durable:
            return await self._queue_coding_run(
                run=run,
                workspace=workspace,
                idempotency_key=idempotency_key,
                input_hash=input_hash,
                bundle_id=bundle_id,
                bundle_hash=bundle_hash,
                project_id=project_id,
                user=user,
            )
        return await self._start_detached_run(
            run=run,
            run_id=run_id,
            agent_cfg=agent_cfg,
            prompt=prompt,
            workspace=workspace,
            timeout=timeout,
        )

    async def _reuse_coding_operation(
        self,
        *,
        input_hash: str,
        idempotency_key: str,
        bundle_id: uuid.UUID | None,
        bundle_created: bool,
        input_mismatch: str,
        missing_run: str,
    ) -> CodingAgentRun | None:
        """Return the run already created for an identical operation key."""
        existing_job = await self.db.scalar(select(ExecutionJob).where(
            ExecutionJob.action == ExecutionJobAction.coding_run.value,
            ExecutionJob.idempotency_key == idempotency_key,
        ))
        if existing_job is None:
            return None
        existing_run = await self._run_for_existing_job(
            existing_job, input_hash, input_mismatch, missing_run,
        )
        if bundle_created and bundle_id is not None:
            await self._delete_unused_bundle(bundle_id)
        return existing_run

    async def _run_for_existing_job(
        self,
        existing_job: ExecutionJob,
        input_hash: str,
        input_mismatch: str,
        missing_run: str,
    ) -> CodingAgentRun:
        """Return the run bound to an existing job after checking its input hash."""
        if (existing_job.payload or {}).get("input_hash") != input_hash:
            raise CodeAgentError(input_mismatch)
        existing_run = await self.db.get(CodingAgentRun, existing_job.coding_run_id)
        if existing_run is None:
            raise CodeAgentError(missing_run)
        return existing_run

    async def _delete_unused_bundle(self, bundle_id: uuid.UUID) -> None:
        """Delete a freshly built context bundle that a reused run does not need."""
        from app.models.agent_run import ContextBundle

        candidate_bundle = await self.db.get(ContextBundle, bundle_id)
        if candidate_bundle is not None:
            await self.db.delete(candidate_bundle)
            await self.db.flush()

    async def _queue_coding_run(
        self,
        *,
        run: CodingAgentRun,
        workspace: Path,
        idempotency_key: str | None,
        input_hash: str,
        bundle_id: uuid.UUID | None,
        bundle_hash: str | None,
        project_id: uuid.UUID,
        user: User,
    ) -> CodingAgentRun:
        """Queue the run as a durable execution job, reusing a concurrent insert."""
        self.db.add(ExecutionJob(
            project_id=project_id,
            coding_run_id=run.id,
            lineage_status="bound",
            action=ExecutionJobAction.coding_run.value,
            idempotency_key=idempotency_key or f"coding_run:{run.id}",
            payload={
                "kind": "coding_run", "coding_run_id": str(run.id),
                "user_id": str(user.id), "input_hash": input_hash,
                "context_bundle_id": str(bundle_id) if bundle_id else None,
                "context_bundle_hash": bundle_hash,
            },
        ))
        try:
            await self.db.flush()
        except IntegrityError:
            await self.db.rollback()
            if idempotency_key is None:
                raise
            import shutil

            shutil.rmtree(workspace, ignore_errors=True)
            existing_job = await self.db.scalar(select(ExecutionJob).where(
                ExecutionJob.action == ExecutionJobAction.coding_run.value,
                ExecutionJob.idempotency_key == idempotency_key,
            ))
            if existing_job is None or (existing_job.payload or {}).get("input_hash") != input_hash:
                raise CodeAgentError("相同 operation_id 已用于不同的编码输入")
            existing_run = await self.db.get(CodingAgentRun, existing_job.coding_run_id)
            if existing_run is None:
                raise CodeAgentError("已有编码任务缺少运行关联")
            return existing_run
        return run

    async def _start_detached_run(
        self,
        *,
        run: CodingAgentRun,
        run_id: uuid.UUID,
        agent_cfg,
        prompt: str,
        workspace: Path,
        timeout: int,
    ) -> CodingAgentRun:
        """Persist the run intent, then execute it in a detached background task."""
        from app.execution.events_stream import commit_and_publish_run_events

        await commit_and_publish_run_events(self.db)
        # Detach: run in background, return immediately.
        task = asyncio.create_task(self._execute(run_id, agent_cfg, prompt, str(workspace), timeout))
        _LIVE_RUNS[run_id] = _LiveRun(task=task, session_id=None)
        return run

    @staticmethod
    def _coding_input_hash(
        *, repository_id: uuid.UUID, project_id: uuid.UUID | None,
        user_id: uuid.UUID, work_item_id: uuid.UUID | None, prompt: str,
        agent_name: str, timeout_seconds: int,
        context_bundle_hash: str | None = None,
        authorization_snapshot: dict | None = None,
    ) -> str:
        payload = json.dumps({
            "schema": 2 if context_bundle_hash is not None or authorization_snapshot is not None else 1,
            "repository_id": str(repository_id),
            "project_id": str(project_id) if project_id else None,
            "user_id": str(user_id), "work_item_id": str(work_item_id) if work_item_id else None,
            "prompt": prompt, "agent_name": agent_name, "timeout_seconds": timeout_seconds,
            **({"context_bundle_hash": context_bundle_hash}
               if context_bundle_hash is not None else {}),
            **({"authorization_snapshot": authorization_snapshot}
               if authorization_snapshot is not None else {}),
        }, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()

    async def _freeze_work_item_context(
        self,
        *,
        user: User,
        repo: Repository,
        work_item_id: uuid.UUID | None,
        execution_budget: dict[str, object],
        parent_run_id: uuid.UUID | None = None,
    ) -> tuple[uuid.UUID | None, str | None, bool]:
        if work_item_id is None:
            return None, None, False

        from app.ai.context_bundle import build_task_context_bundle, save_context_bundle
        from app.models.agent_run import AgentRun, ContextBundle
        from app.models.work_item import WorkItem
        from app.work_items.access import WorkItemPrincipal

        if parent_run_id is not None:
            parent = await self.db.get(AgentRun, parent_run_id)
            if (
                parent is None or parent.user_id != user.id
                or parent.project_id != repo.project_id
                or parent.work_item_id != work_item_id
            ):
                raise CodeAgentError("父运行与编码事项身份不一致", status_code=403)
            if parent.context_bundle_id is not None:
                bundle = await self.db.get(ContextBundle, parent.context_bundle_id)
                if bundle is None or bundle.created_by != user.id:
                    raise CodeAgentError("父运行缺少有效的固定事项快照", status_code=409)
                return bundle.id, bundle.input_hash, False

        item = await self.db.get(WorkItem, work_item_id)
        if item is None or item.project_id != repo.project_id:
            raise CodeAgentError("事项不存在或与仓库不属于同一项目", status_code=422)
        if item.target_repository_id is not None and item.target_repository_id != repo.id:
            raise CodeAgentError("事项指定的目标仓库与编码仓库不一致", status_code=422)
        principal = WorkItemPrincipal.from_request(user)
        bundle = await build_task_context_bundle(
            self.db,
            principal,
            item,
            execution_budget=execution_budget,
        )
        bundle_id = await save_context_bundle(self.db, principal, item, bundle)
        return bundle_id, bundle["input_hash"], True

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
        operation_id: uuid.UUID | None = None,
    ) -> CodingAgentRun:
        """R04: internal interface for business-agent delegation.

        Unlike :meth:`start_run` (human-facing, always prepares its own
        workspace and returns immediately), this interface accepts an
        EXISTING workspace (reused sandbox clone), records delegation
        lineage (``parent_run_id``), and can execute inline — the agent
        tool awaits the coding result within the tool call. The run intent
        is committed first; execution then proceeds in its own session.
        """
        await self._ensure_work_item_ready(work_item_id)
        agent_cfg = self._resolve_agent(agent_name)
        if not agent_cfg.enabled:
            raise CodeAgentError(f"coding agent '{agent_cfg.name}' 已被禁用")
        repo = await self.db.get(Repository, repository_id)
        if repo is None:
            raise CodeAgentError(f"仓库不存在: {repository_id}")
        durable = self._require_durable_delegation(mode, repo, parent_run_id, operation_id)

        workspace = await self._delegation_workspace(repo, workspace_path)
        base_revision = await self._git_rev(workspace)
        timeout = timeout_seconds or self._settings.default_timeout_seconds
        authorization_snapshot = await self._delegation_authorization(
            user, repo, parent_run_id,
        )
        bundle_id, bundle_hash, bundle_created = await self._freeze_work_item_context(
            user=user,
            repo=repo,
            work_item_id=work_item_id,
            execution_budget={"timeout_seconds": timeout},
            parent_run_id=parent_run_id,
        )
        input_hash = self._coding_input_hash(
            repository_id=repo.id, project_id=repo.project_id, user_id=user.id,
            work_item_id=work_item_id, prompt=prompt, agent_name=agent_cfg.name,
            timeout_seconds=timeout, context_bundle_hash=bundle_hash,
            authorization_snapshot=authorization_snapshot,
        )
        idempotency_key = (
            f"coding_delegate:{parent_run_id}:{operation_id}" if durable else None
        )
        if idempotency_key:
            existing_run = await self._reuse_delegation(
                input_hash=input_hash,
                idempotency_key=idempotency_key,
                bundle_id=bundle_id,
                bundle_created=bundle_created,
                workspace_path=workspace_path,
                workspace=workspace,
            )
            if existing_run is not None:
                return existing_run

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
            context_bundle_id=bundle_id,
            input_version=input_hash,
            authorization_snapshot=authorization_snapshot,
            parent_run_id=parent_run_id,
        )
        self.db.add(run)
        await self.db.flush()
        run_id = run.id
        from app.execution.events_stream import append_run_event

        await append_run_event(
            self.db, run_id=run_id, type="queued", payload={"status": run.status},
            attempt=1,
        )

        if durable:
            return await self._queue_delegation(
                run=run,
                repo=repo,
                idempotency_key=idempotency_key,
                input_hash=input_hash,
                bundle_id=bundle_id,
                bundle_hash=bundle_hash,
                parent_run_id=parent_run_id,
                operation_id=operation_id,
                user=user,
            )
        return await self._start_delegated_run(
            run=run,
            run_id=run_id,
            agent_cfg=agent_cfg,
            prompt=prompt,
            workspace=workspace,
            timeout=timeout,
            mode=mode,
        )

    def _require_durable_delegation(
        self,
        mode: str,
        repo: Repository,
        parent_run_id: uuid.UUID | None,
        operation_id: uuid.UUID | None,
    ) -> bool:
        """Validate durable delegation preconditions and return the durable flag."""
        durable = mode == "durable"
        if not durable:
            return False
        if not get_settings().execution.job_dispatch:
            raise CodeAgentError("持久编码派发尚未启用")
        if repo.project_id is None or parent_run_id is None or operation_id is None:
            raise CodeAgentError("持久委托缺少项目、父运行或操作键")
        return True

    async def _delegation_workspace(
        self, repo: Repository, workspace_path: str | None,
    ) -> Path:
        """Return the delegated workspace path, cloning one when it was not given."""
        if workspace_path is not None:
            return Path(workspace_path)
        return await self._prepare_workspace(repo)

    async def _delegation_authorization(
        self, user: User, repo: Repository, parent_run_id: uuid.UUID | None,
    ) -> dict | None:
        """Return the caller snapshot, inheriting the parent run's snapshot when set."""
        from app.core.execution_context import snapshot_execution_authorization

        authorization_snapshot: dict | None = snapshot_execution_authorization(user.id)
        if parent_run_id is None:
            return authorization_snapshot
        from app.models.agent_run import AgentRun

        parent = await self.db.get(AgentRun, parent_run_id)
        if (
            parent is None or parent.user_id != user.id
            or parent.project_id != repo.project_id
        ):
            raise CodeAgentError("父运行与编码任务身份不一致", status_code=403)
        if parent.authorization_snapshot is not None:
            return parent.authorization_snapshot
        return authorization_snapshot

    async def _reuse_delegation(
        self,
        *,
        input_hash: str,
        idempotency_key: str,
        bundle_id: uuid.UUID | None,
        bundle_created: bool,
        workspace_path: str | None,
        workspace: Path,
    ) -> CodingAgentRun | None:
        """Return the run already created for an identical delegation key."""
        existing_job = await self.db.scalar(select(ExecutionJob).where(
            ExecutionJob.action == ExecutionJobAction.coding_run.value,
            ExecutionJob.idempotency_key == idempotency_key,
        ))
        if existing_job is None:
            return None
        existing_run = await self._run_for_existing_job(
            existing_job,
            input_hash,
            "相同父运行步骤已用于不同的编码输入",
            "已有委托缺少编码运行关联",
        )
        if bundle_created and bundle_id is not None:
            await self._delete_unused_bundle(bundle_id)
        if workspace_path is None:
            import shutil

            shutil.rmtree(workspace, ignore_errors=True)
        return existing_run

    async def _queue_delegation(
        self,
        *,
        run: CodingAgentRun,
        repo: Repository,
        idempotency_key: str | None,
        input_hash: str,
        bundle_id: uuid.UUID | None,
        bundle_hash: str | None,
        parent_run_id: uuid.UUID | None,
        operation_id: uuid.UUID | None,
        user: User,
    ) -> CodingAgentRun:
        """Queue a delegated coding run as a durable execution job."""
        self.db.add(ExecutionJob(
            project_id=repo.project_id,
            coding_run_id=run.id,
            lineage_status="bound",
            action=ExecutionJobAction.coding_run.value,
            idempotency_key=idempotency_key,
            payload={
                "kind": "coding_run", "coding_run_id": str(run.id),
                "user_id": str(user.id), "input_hash": input_hash,
                "context_bundle_id": str(bundle_id) if bundle_id else None,
                "context_bundle_hash": bundle_hash,
                "parent_run_id": str(parent_run_id),
                "operation_id": str(operation_id),
            },
        ))
        await self.db.flush()
        return run

    async def _start_delegated_run(
        self,
        *,
        run: CodingAgentRun,
        run_id: uuid.UUID,
        agent_cfg,
        prompt: str,
        workspace: Path,
        timeout: int,
        mode: str,
    ) -> CodingAgentRun:
        """Commit the run intent, start execution and await it in inline mode."""
        # Commit the run intent BEFORE the execution session starts, or it
        # cannot see the row at all. This also publishes the durable cursor.
        from app.execution.events_stream import commit_and_publish_run_events

        await commit_and_publish_run_events(self.db)

        task = asyncio.create_task(
            self._execute(run_id, agent_cfg, prompt, str(workspace), timeout)
        )
        _LIVE_RUNS[run_id] = _LiveRun(task=task, session_id=None)
        if mode == "inline":
            try:
                await task
            finally:
                _LIVE_RUNS.pop(run_id, None)
            await self._refresh_inline_run(run)
        return run

    async def _refresh_inline_run(self, run: CodingAgentRun) -> None:
        """Sync the caller's run copy after inline delegation finished."""
        # The execution session updated the row; sync the caller's copy
        # so inline delegation can inspect the terminal result. If the
        # execution removed/lost the row, the stale instance is left for
        # the caller's own lookup to report the loss.
        try:
            await self.db.refresh(run)
        except Exception:  # noqa: BLE001  # row removed mid-flight
            pass

    async def _ensure_work_item_ready(
        self, work_item_id: uuid.UUID | None
    ) -> None:
        from app.work_items.execution_readiness import (
            get_unresolved_required_clarifications,
        )

        questions = await get_unresolved_required_clarifications(
            self.db, work_item_id
        )
        if questions:
            raise CodeAgentError(
                "事项尚有未解决的必答澄清问题",
                status_code=409,
            )

    async def cancel_run(self, run_id: uuid.UUID, user: User) -> CodingAgentRun:
        run = await self.db.get(CodingAgentRun, run_id)
        if run is None:
            raise CodeAgentError("运行不存在")
        await self._require_cancel_permission(run, user)
        from app.execution.jobs import request_run_cancel

        outcome = await request_run_cancel(
            self.db, run_id=run.id, action=ExecutionJobAction.coding_run,
        )
        early_result = await self._cancellation_result(run, outcome)
        if early_result is not None:
            return early_result
        await self._stop_live_run(run_id, run)
        await self._mark_legacy_cancelled(run, outcome)
        return run

    async def _require_cancel_permission(self, run: CodingAgentRun, user: User) -> None:
        """Require ownership or project edit permission to cancel the run."""
        if run.user_id == user.id:
            return
        if run.project_id is None:
            raise CodeAgentError("无权取消他人启动的运行")
        from app.core.permissions import ensure_project_permission
        from app.models.permission import PermissionAction, PermissionResource

        await ensure_project_permission(
            self.db, user, run.project_id,
            PermissionResource.code_agent, PermissionAction.edit,
        )

    async def _cancellation_result(
        self, run: CodingAgentRun, outcome: CancellationOutcome,
    ) -> CodingAgentRun | None:
        """Handle outcomes that finish here; return the run when it is terminal."""
        from app.execution.jobs import CancellationOutcome

        if outcome == CancellationOutcome.cancelled:
            run.status = CodingAgentRunStatus.cancelled.value
            run.finished_at = datetime.now(UTC).replace(tzinfo=None)
            setattr(run, "cancel_requested", True)
            await self.db.flush()
            return run
        if outcome == CancellationOutcome.cancel_requested:
            setattr(run, "cancel_requested", True)
            await self.db.flush()
            return run
        if outcome == CancellationOutcome.already_terminal:
            await self.db.refresh(run)
            return run
        if outcome == CancellationOutcome.not_found and run.status not in {
            CodingAgentRunStatus.pending.value, CodingAgentRunStatus.running.value,
        }:
            return run
        return None

    async def _stop_live_run(self, run_id: uuid.UUID, run: CodingAgentRun) -> None:
        """Stop the local ACP process when this instance owns the live task."""
        live = _LIVE_RUNS.get(run_id)
        if not live:
            return
        live.cancelled = True
        if live.session_id and live.client:
            await live.client.cancel(live.session_id)
        live.task.cancel()
        await asyncio.gather(live.task, return_exceptions=True)
        await self.db.refresh(run)

    async def _mark_legacy_cancelled(
        self, run: CodingAgentRun, outcome: CancellationOutcome,
    ) -> None:
        """Flip a pending legacy run to cancelled when no durable job remains."""
        from app.execution.jobs import CancellationOutcome

        if run.status not in {
            CodingAgentRunStatus.pending.value,
            CodingAgentRunStatus.running.value,
        }:
            return
        # Legacy execution has no durable job; absence of a live task
        # means no local ACP process remains to stop.
        run.status = CodingAgentRunStatus.cancelled.value
        run.finished_at = datetime.now(UTC).replace(tzinfo=None)
        await self.db.flush()
        if outcome == CancellationOutcome.not_found:
            from app.execution.events_stream import append_run_event

            await append_run_event(
                self.db, run_id=run.id, type="cancelled",
                payload={"phase": "legacy_process_stopped", "status": run.status},
                attempt=1,
            )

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
        await self._populate_cancel_requested([run])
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
        runs = list(result.scalars().all())
        await self._populate_cancel_requested(runs)
        return runs

    async def _populate_cancel_requested(self, runs: list[CodingAgentRun]) -> None:
        if not runs:
            return
        rows = await self.db.execute(
            select(ExecutionJob.coding_run_id, ExecutionJob.cancel_requested).where(
                ExecutionJob.coding_run_id.in_({run.id for run in runs}),
            )
        )
        flags: dict[uuid.UUID, bool] = {}
        for run_id, requested in rows:
            if run_id is not None:
                flags[run_id] = flags.get(run_id, False) or bool(requested)
        for run in runs:
            setattr(run, "cancel_requested", flags.get(run.id, False))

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
                frozen_prompt = await self._prompt_with_frozen_context(
                    session, run, prompt,
                )
                run.status = CodingAgentRunStatus.running.value
                run.started_at = datetime.now(UTC).replace(tzinfo=None)
                from app.execution.events_stream import (
                    append_run_event, commit_and_publish_run_events,
                )

                await append_run_event(
                    session, run_id=run.id, type="started",
                    payload={"status": run.status}, attempt=1,
                )
                await commit_and_publish_run_events(session)
                await asyncio.wait_for(
                    self._run_agent_once(
                        session, run, live, agent_cfg, frozen_prompt, workspace,
                    ),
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
                run.finished_at = datetime.now(UTC).replace(tzinfo=None)
                _LIVE_RUNS.pop(run_id, None)
                try:
                    if run.status != CodingAgentRunStatus.completed.value:
                        from app.execution.events_stream import append_run_event

                        event_type = (
                            "cancelled" if run.status == CodingAgentRunStatus.cancelled.value
                            else "timed_out" if run.status == CodingAgentRunStatus.timed_out.value
                            else "error"
                        )
                        await append_run_event(
                            session, run_id=run.id, type=event_type,
                            payload={"status": run.status, "error": run.error}, attempt=1,
                        )
                    from app.execution.events_stream import commit_and_publish_run_events

                    await asyncio.shield(commit_and_publish_run_events(session))
                except Exception:
                    pass

    async def run_durable(
        self, *, run_id: uuid.UUID, lease,
    ) -> CodingAgentRun:
        """Execute one leased coding attempt in a fresh, recorded workspace."""
        run, job, attempt = await self._load_durable_attempt(run_id, lease)
        from app.core.execution_context import reset_execution_context, set_execution_context
        from app.execution.authorization import authorize_coding_run
        from app.execution.events_stream import append_run_event

        agent_cfg = self._resolve_agent(run.agent_name)
        _, current_context = await authorize_coding_run(self.db, run)
        context_token = set_execution_context(current_context)
        try:
            frozen_prompt = await self._prompt_with_frozen_context(
                self.db, run, run.prompt,
            )
        finally:
            reset_execution_context(context_token)
        seed = Path(run.workspace_path)
        attempt_workspace = seed.parent / f"{run.id}-attempt-{attempt.attempt}"
        attempt.workspace_path = str(attempt_workspace)

        await lease.ensure_current(self.db, lock=True)
        run.status = CodingAgentRunStatus.running.value
        run.started_at = datetime.now(UTC).replace(tzinfo=None)
        await append_run_event(
            self.db, run_id=run.id, type="started",
            payload={"status": run.status}, attempt=attempt.attempt,
        )
        await self._commit_durable_stage("commit_attempt_start")
        await self._run_durable_attempt(
            run=run,
            agent_cfg=agent_cfg,
            frozen_prompt=frozen_prompt,
            seed=seed,
            attempt_workspace=attempt_workspace,
            lease=lease,
            attempt=attempt,
            job_id=job.id,
        )
        return run

    async def _load_durable_attempt(
        self, run_id: uuid.UUID, lease,
    ) -> tuple[CodingAgentRun, ExecutionJob, ExecutionAttempt]:
        """Load the run, job and leased attempt and require they belong together."""
        run = await self.db.get(CodingAgentRun, run_id, populate_existing=True)
        if run is None:
            raise CodeAgentError("编码运行不存在")
        job = await self.db.get(ExecutionJob, lease.job_id, populate_existing=True)
        attempt = await self.db.scalar(select(ExecutionAttempt).where(
            ExecutionAttempt.job_id == lease.job_id,
            ExecutionAttempt.lease_token == lease.token,
        ))
        if (job is None or job.coding_run_id != run.id or attempt is None
                or attempt.attempt != job.attempt_count):
            raise CodeAgentError("编码运行与执行尝试关联无效")
        return run, job, attempt

    async def _commit_durable_stage(self, stage: str) -> None:
        """Commit run events, naming the stage when the database rejects it."""
        from sqlalchemy.exc import DBAPIError

        from app.execution.events_stream import commit_and_publish_run_events

        try:
            await commit_and_publish_run_events(self.db)
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, DBAPIError):
                raise CodeAgentError(f"coding_attempt_{stage}:{type(exc).__name__}") from None
            raise

    async def _run_durable_attempt(
        self,
        *,
        run: CodingAgentRun,
        agent_cfg,
        frozen_prompt: str,
        seed: Path,
        attempt_workspace: Path,
        lease,
        attempt: ExecutionAttempt,
        job_id: uuid.UUID,
    ) -> None:
        """Prepare the attempt workspace, run ACP and record a durable failure."""
        from app.core.execution_context import reset_execution_context, set_execution_context
        from app.execution.authorization import authorize_coding_run

        stage = "prepare_attempt_workspace"
        try:
            if not attempt_workspace.exists():
                import shutil

                shutil.copytree(seed, attempt_workspace)
            stage = "run_acp"
            _, current_context = await authorize_coding_run(self.db, run)
            effect_context_token = set_execution_context(current_context)
            try:
                await asyncio.wait_for(
                    self._run_agent_once(
                        self.db, run, None, agent_cfg, frozen_prompt,
                        str(attempt_workspace), lease=lease, attempt_number=attempt.attempt,
                        job_id=job_id, attempt_id=attempt.id,
                    ),
                    timeout=run.timeout_seconds or self._settings.default_timeout_seconds,
                )
            finally:
                reset_execution_context(effect_context_token)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            await self._record_durable_failure(run, attempt, exc, stage, lease)

    async def _record_durable_failure(
        self,
        run: CodingAgentRun,
        attempt: ExecutionAttempt,
        exc: Exception,
        stage: str,
        lease,
    ) -> None:
        """Persist a failed durable attempt and keep the lease fence current."""
        from sqlalchemy.exc import DBAPIError

        from app.execution.events_stream import append_run_event, commit_and_publish_run_events

        if isinstance(exc, DBAPIError):
            raise CodeAgentError(f"coding_attempt_{stage}:{type(exc).__name__}") from None
        await lease.ensure_current(self.db, lock=True)
        run.status = (CodingAgentRunStatus.timed_out.value
                      if isinstance(exc, TimeoutError)
                      else CodingAgentRunStatus.failed.value)
        run.error = ("运行超时" if isinstance(exc, TimeoutError)
                     else f"{stage}:{type(exc).__name__}")[:4000]
        run.finished_at = datetime.now(UTC).replace(tzinfo=None)
        await append_run_event(
            self.db,
            run_id=run.id,
            type=("timed_out" if run.status == CodingAgentRunStatus.timed_out.value else "error"),
            payload={"status": run.status, "error": run.error},
            attempt=attempt.attempt,
        )
        await commit_and_publish_run_events(self.db)

    async def _prompt_with_frozen_context(
        self, session: AsyncSession, run: CodingAgentRun, prompt: str,
    ) -> str:
        if run.context_bundle_id is None:
            return prompt
        from app.ai.context_bundle import render_bundle_context
        from app.models.agent_run import ContextBundle

        bundle = await session.get(ContextBundle, run.context_bundle_id)
        if (
            bundle is None or bundle.project_id != run.project_id
            or bundle.work_item_id != run.work_item_id
            or bundle.created_by != run.user_id
        ):
            raise CodeAgentError("运行固定事项快照不存在或关联不一致", status_code=409)
        return "\n\n".join((prompt, render_bundle_context(bundle.bundle)))

    async def _run_agent_once(
        self,
        session: AsyncSession,
        run: CodingAgentRun,
        live: _LiveRun | None,
        agent_cfg,
        prompt: str,
        workspace: str,
        lease=None,
        attempt_number: int = 1,
        job_id: uuid.UUID | None = None,
        attempt_id: uuid.UUID | None = None,
    ) -> None:
        async with ACPClient.for_agent(
            agent_cfg, run_id=run.id, attempt=attempt_number, workspace_path=workspace,
        ) as client:
            if live:
                live.client = client
            await client.initialize()
            session_id = await client.start_session(workspace)
            if live:
                live.session_id = session_id
            seq = await self._next_event_seq(session, run)
            await self._persist_acp_usage(
                session,
                run,
                attempt_number=attempt_number,
                job_id=job_id,
                attempt_id=attempt_id,
            )
            await self._stream_prompt_events(
                session,
                run,
                live,
                client,
                session_id,
                agent_cfg,
                prompt,
                seq,
                lease=lease,
                attempt_number=attempt_number,
                job_id=job_id,
                attempt_id=attempt_id,
            )

        # Capture changes after the agent finishes.
        diff, changed = await self._capture_changes(Path(workspace), run.base_revision)
        snapshot = await capture_change_snapshot(str(Path(workspace)), run.base_revision)
        if lease is not None:
            await lease.ensure_current(session, lock=True)
        run.diff = diff
        run.changed_files = json.dumps(changed, ensure_ascii=False) if changed else None

        if run.project_id is not None:
            await self._store_snapshot_artifact(
                session,
                run,
                snapshot,
                project_id=run.project_id,
                attempt_number=attempt_number,
                attempt_id=attempt_id,
                lease=lease,
            )
        await self._complete_run(session, run, attempt_number)

    async def _stream_prompt_events(
        self,
        session: AsyncSession,
        run: CodingAgentRun,
        live: _LiveRun | None,
        client: ACPClient,
        session_id: str,
        agent_cfg,
        prompt: str,
        seq: int,
        *,
        lease,
        attempt_number: int,
        job_id: uuid.UUID | None,
        attempt_id: uuid.UUID | None,
    ) -> None:
        """Persist each streamed ACP event and stop when the run is cancelled."""
        async for event in client.prompt(
            session_id, prompt, max_tokens=agent_cfg.max_tokens
        ):
            if live and live.cancelled:
                raise asyncio.CancelledError()
            seq += 1
            if lease is not None:
                await lease.ensure_current(session, lock=True)
            if event.kind == "usage":
                await self._persist_acp_usage(
                    session,
                    run,
                    attempt_number=attempt_number,
                    job_id=job_id,
                    attempt_id=attempt_id,
                    payload=event.payload,
                )
            await self._persist_and_publish_event(
                session, run, seq, event, attempt_number,
            )
            if event.kind == "done":
                run.summary = (event.payload.get("text") or "")[:10000]
                return

    async def _persist_and_publish_event(
        self,
        session: AsyncSession,
        run: CodingAgentRun,
        seq: int,
        event: ACPEvent,
        attempt_number: int,
    ) -> None:
        """Persist one ACP event and publish its redacted durable run event."""
        await self._persist_event(session, run, seq, event)
        from app.execution.events_stream import (
            append_run_event, commit_and_publish_run_events,
        )
        from app.execution.redaction import redact_execution_value

        await append_run_event(
            session,
            run_id=run.id,
            type="step",
            payload={
                "source": "acp", "kind": event.kind,
                "payload": redact_execution_value(event.payload),
            },
            attempt=attempt_number,
        )
        await commit_and_publish_run_events(session)

    async def _next_event_seq(self, session: AsyncSession, run: CodingAgentRun) -> int:
        """Return the highest persisted run-event sequence for the run."""
        return int(await session.scalar(
            select(func.coalesce(func.max(CodingAgentRunEvent.seq), 0)).where(
                CodingAgentRunEvent.run_id == run.id,
            )
        ) or 0)

    async def _store_snapshot_artifact(
        self,
        session: AsyncSession,
        run: CodingAgentRun,
        snapshot: ChangeSnapshot,
        *,
        project_id: uuid.UUID,
        attempt_number: int,
        attempt_id: uuid.UUID | None,
        lease,
    ) -> None:
        """Store the final change snapshot as a trusted delivery artifact."""
        from app.delivery.artifacts import content_tree_digest, store_artifact
        from app.execution.authorization import authorize_coding_run
        from app.work_items.access import WorkItemPrincipal

        user, current_context = await authorize_coding_run(session, run)
        snapshot_data = snapshot.to_dict()
        snapshot_bytes = json.dumps(
            snapshot_data,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        await store_artifact(
            session,
            WorkItemPrincipal(user, current_context.scopes),
            project_id=project_id,
            work_item_id=run.work_item_id,
            repository_id=run.repository_id,
            run_id=run.id,
            attempt_id=attempt_id,
            attempt=attempt_number,
            input_version=run.input_version,
            content=snapshot_bytes,
            kind="change_snapshot",
            trust_source="trusted_runner",
            operation_id=f"coding-snapshot:{run.id}:{attempt_number}",
            base_revision=snapshot.base_revision or None,
            head_revision=snapshot.head_revision,
            target_tree=content_tree_digest(snapshot_data["files"]),
            manifest=snapshot_data,
        )
        if lease is not None:
            await lease.ensure_current(session, lock=True)

    async def _complete_run(
        self, session: AsyncSession, run: CodingAgentRun, attempt_number: int,
    ) -> None:
        """Mark the run completed and publish its terminal run event."""
        run.status = CodingAgentRunStatus.completed.value
        run.finished_at = datetime.now(UTC).replace(tzinfo=None)
        from app.execution.events_stream import append_run_event, commit_and_publish_run_events

        await append_run_event(
            session, run_id=run.id, type="done",
            payload={"status": run.status, "summary": run.summary},
            attempt=attempt_number,
        )
        await commit_and_publish_run_events(session)

    async def _persist_acp_usage(
        self,
        session: AsyncSession,
        run: CodingAgentRun,
        *,
        attempt_number: int,
        job_id: uuid.UUID | None,
        attempt_id: uuid.UUID | None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Keep one cumulative ACP cost snapshot per child run attempt.

        ACP ``used`` and ``size`` describe session context occupancy, not model
        prompt/completion tokens. The structured event remains in the coding
        run event log; accounting token counters therefore remain zero and the
        measurement status explicitly records that token usage is unknown.
        """
        if run.project_id is None:
            return
        call_id = f"acp:{run.id}:attempt:{attempt_number}"
        record = await session.scalar(select(AIUsageRecord).where(
            AIUsageRecord.call_id == call_id,
        ))
        if record is None:
            record = AIUsageRecord(
                call_id=call_id,
                project_id=run.project_id,
                user_id=run.user_id,
                task_type="coding_agent",
                subject_id=str(run.id),
                run_id=run.parent_run_id,
                job_id=job_id,
                attempt_id=attempt_id,
                work_item_id=run.work_item_id,
                provider="coding_agent",
                model=run.agent_name,
                prompt_tokens=0,
                completion_tokens=0,
                cached_tokens=0,
                total_tokens=0,
                pricing_version="acp-session-cumulative",
                cost_usd=None,
                measurement_status="acp_session_usage_unreported",
            )
            session.add(record)
            await session.flush()

        if payload is not None:
            if "cost" not in payload:
                if record.cost_usd is None:
                    record.measurement_status = "acp_session_cost_unreported_tokens_unknown"
            else:
                cost = payload["cost"]
                amount = cost.get("amount") if isinstance(cost, dict) else None
                currency = cost.get("currency") if isinstance(cost, dict) else None
                parsed_cost = None
                if currency == "USD" and isinstance(amount, (str, int, float, Decimal)):
                    try:
                        candidate = Decimal(str(amount))
                        if candidate.is_finite() and candidate >= 0:
                            parsed_cost = candidate
                    except InvalidOperation:
                        pass
                record.cost_usd = parsed_cost
                record.measurement_status = (
                    "acp_session_usd_tokens_unknown" if parsed_cost is not None
                    else "acp_session_cost_unpriced_tokens_unknown"
                )
            await session.flush()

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
