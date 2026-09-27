"""Coding-agent (ACP) HTTP endpoints.

* ``GET  /api/v1/code-agent/agents`` — list configured coding agents
* ``POST /api/v1/code-agent/runs``   — start a new coding-agent run (returns
  immediately; the run continues in the background)
* ``GET  /api/v1/code-agent/runs``   — list runs
* ``GET  /api/v1/code-agent/runs/{id}`` — single run with events
* ``POST /api/v1/code-agent/runs/{id}/cancel`` — cancel a running run
"""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.code_agent.schemas import (
    AgentInfo,
    CodingAgentRunListResponse,
    CodingAgentRunEventOut,
    CodingAgentRunRequest,
    CodingAgentRunResponse,
)
from app.code_agent.service import CodeAgentError, CodeAgentService
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.repository import Repository
from app.models.work_item import WorkItem
from app.models.user import User
from app.execution.events_stream import commit_and_publish_run_events

router = APIRouter(prefix="/code-agent", tags=["Coding Agent (ACP)"])


@router.get("/agents", response_model=list[AgentInfo], summary="列出已配置的 coding agent")
async def list_agents(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return CodeAgentService(db).list_agents()


@router.post(
    "/runs",
    response_model=CodingAgentRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="启动一个 coding agent 编码任务（后台执行）",
)
async def start_coding_run(
    request: CodingAgentRunRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = await db.get(Repository, request.repository_id)
    if not repo:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "仓库不存在")
    await ensure_project_permission(
        db, current_user, repo.project_id,
        PermissionResource.code_agent, PermissionAction.create,
    )
    if request.project_id and request.project_id != repo.project_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "project_id 与仓库所属项目不一致")
    effective_project = request.project_id or repo.project_id
    if request.work_item_id is not None:
        item = await db.get(WorkItem, request.work_item_id)
        if item is None or item.project_id != effective_project:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "工作项不存在或不属于该项目")
    service = CodeAgentService(db)
    try:
        run = await service.start_run(
            user=current_user,
            repository_id=request.repository_id,
            prompt=request.prompt,
            agent_name=request.agent_name,
            project_id=request.project_id,
            timeout_seconds=request.timeout_seconds,
            work_item_id=request.work_item_id,
            operation_id=request.operation_id,
        )
    except CodeAgentError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    await commit_and_publish_run_events(db)
    run = await service.get_run(run.id)
    return _to_response(run)


@router.get("/runs", response_model=CodingAgentRunListResponse, summary="列出 coding agent 运行记录")
async def list_coding_runs(
    project_id: uuid.UUID = Query(...),
    repository_id: uuid.UUID | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.code_agent, PermissionAction.view,
    )
    service = CodeAgentService(db)
    runs = await service.list_runs(
        repository_id=repository_id,
        project_id=project_id,
        user_id=current_user.id,
        limit=limit,
    )
    return CodingAgentRunListResponse(items=[_to_response(r, include_details=False) for r in runs], total=len(runs))


@router.get("/runs/{run_id}", response_model=CodingAgentRunResponse, summary="获取单次运行详情（含事件流）")
async def get_coding_run(
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = CodeAgentService(db)
    try:
        run = await service.get_run(run_id)
    except CodeAgentError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    await _authorize_run(db, current_user, run)
    return _to_response(run)


@router.post("/runs/{run_id}/cancel", response_model=CodingAgentRunResponse, summary="取消运行中的 coding agent 任务")
async def cancel_coding_run(
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    lookup = CodeAgentService(db)
    try:
        existing = await lookup.get_run(run_id)
    except CodeAgentError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    if existing.user_id != current_user.id:
        if existing.project_id is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "无权取消该运行")
        await ensure_project_permission(
            db, current_user, existing.project_id,
            PermissionResource.code_agent, PermissionAction.edit,
        )
    service = CodeAgentService(db)
    try:
        run = await service.cancel_run(run_id, current_user)
    except CodeAgentError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    await commit_and_publish_run_events(db)
    return _to_response(run)


async def _authorize_run(db: AsyncSession, user: User, run) -> None:
    if run.user_id == user.id:
        return
    if not run.project_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权访问该运行")
    await ensure_project_permission(
        db, user, run.project_id,
        PermissionResource.code_agent, PermissionAction.administer,
    )

def _parse_changed_files(raw: str | None) -> list[str] | None:
    """Parse the stored changed-files JSON, tolerating bad payloads."""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None


def _event_out(e) -> CodingAgentRunEventOut:
    return CodingAgentRunEventOut(
        seq=e.seq,
        kind=e.kind,
        payload=_loads(e.payload),
        created_at=e.created_at,
    )


def _to_response(run, include_details: bool = True) -> CodingAgentRunResponse:
    return CodingAgentRunResponse(
        id=run.id,
        repository_id=run.repository_id,
        project_id=run.project_id,
        user_id=run.user_id,
        agent_name=run.agent_name,
        prompt=run.prompt if include_details else run.prompt[:500],
        base_revision=run.base_revision,
        status=run.status,
        cancel_requested=bool(getattr(run, "cancel_requested", False)),
        summary=run.summary,
        diff=run.diff[:1_000_000] if include_details and run.diff else None,
        changed_files=_parse_changed_files(run.changed_files) if include_details else None,
        error=run.error[:4000] if include_details and run.error else None,
        timeout_seconds=run.timeout_seconds,
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
        updated_at=run.updated_at,
        events=[
            _event_out(e)
            for e in ((run.events or [])[-200:] if include_details else [])
        ],
    )


def _loads(raw: str | None) -> dict | None:
    import json

    if not raw:
        return None
    try:
        value = _sanitize_event(json.loads(raw))
        return value if isinstance(value, dict) else None
    except (json.JSONDecodeError, TypeError):
        return None


def _sanitize_event(value, key: str = ""):
    sensitive = {"token", "secret", "password", "api_key", "authorization", "private_key"}
    if key.lower() in sensitive and value:
        return "***"
    if isinstance(value, dict):
        return {k: _sanitize_event(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_event(item) for item in value[:200]]
    if isinstance(value, str) and len(value) > 20_000:
        return value[:20_000] + "...[truncated]"
    return value
