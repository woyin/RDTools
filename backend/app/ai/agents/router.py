"""Agent HTTP endpoints.

* ``POST /api/v1/ai/agents/run``   — start a new agent run (blocking until done
  or until an approval is required).
* ``GET  /api/v1/ai/agents/runs``  — list runs (optionally filtered by project).
* ``GET  /api/v1/ai/agents/runs/{id}`` — get a single run with all its steps.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.schemas import (
    AgentRunListResponse,
    AgentRunRequest,
    AgentRunResponse,
    AgentStepOut,
)
from app.ai.agents.service import AgentService
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.execution.events_stream import commit_and_publish_run_events

router = APIRouter(prefix="/ai/agents", tags=["AI Agent"])


from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.repository import Repository
from app.models.work_item import WorkItem


async def ensure_run_visible(db, user: User, run) -> None:
    """Shared run visibility (R03): the initiator always sees the run; a
    project run is visible to that project's viewers. Private runs (no
    project) belong to the initiator alone."""
    if run.user_id == user.id:
        return
    if run.project_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权访问该运行")
    await ensure_project_permission(
        db, user, run.project_id,
        PermissionResource.code_agent, PermissionAction.view,
    )


@router.post(
    "/run",
    response_model=AgentRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="启动一个 AI Agent 任务",
)
async def start_agent_run(
    request: AgentRunRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # R03: everything the run references must live inside the declared
    # project (and the caller must be allowed to create there).
    if request.project_id is not None:
        await ensure_project_permission(
            db, current_user, request.project_id,
            PermissionResource.code_agent, PermissionAction.create,
        )
    if request.work_item_id is not None:
        item = await db.get(WorkItem, request.work_item_id)
        if item is None or (
            request.project_id is not None and item.project_id != request.project_id
        ):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "工作项不存在或不属于该项目",
            )
    if request.repository_id is not None:
        repo = await db.get(Repository, request.repository_id)
        if repo is None or (
            request.project_id is not None and repo.project_id != request.project_id
        ):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "仓库不存在或不属于该项目",
            )

    service = AgentService(db)
    run = await service.start_run_background(
        user=current_user,
        operation_id=request.operation_id,
        execution_mode=request.execution_mode,
        goal=request.goal,
        project_id=request.project_id,
        context=request.context,
        max_steps=request.max_steps,
        work_item_id=request.work_item_id,
        repository_id=request.repository_id,
    )
    await db.commit()
    return _to_response(run)


@router.get(
    "/runs",
    response_model=AgentRunListResponse,
    summary="列出 Agent 运行记录",
)
async def list_agent_runs(
    project_id: uuid.UUID | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = AgentService(db)
    runs = await service.list_runs(
        project_id=project_id, user_id=current_user.id, limit=limit
    )
    return AgentRunListResponse(
        items=[_to_response(r) for r in runs], total=len(runs)
    )


@router.get(
    "/runs/{run_id}",
    response_model=AgentRunResponse,
    summary="获取单个 Agent 运行详情（含步骤）",
)
async def get_agent_run(
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = AgentService(db)
    run = await service.get_run(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent run not found")
    await ensure_run_visible(db, current_user, run)
    return _to_response(run)


@router.get(
    "/runs/{run_id}/stream",
    summary="订阅 Agent 运行的实时步骤事件 (SSE)",
)
async def stream_agent_run(
    run_id: uuid.UUID,
    request: Request,
    after_seq: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Replay and stream durable run events, waking from Redis hints when available."""
    import json
    from app.events.service import event_service

    run = await AgentService(db).get_run(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent run not found")
    await ensure_run_visible(db, current_user, run)

    cursor = after_seq
    last_event_id = request.headers.get("last-event-id")
    if last_event_id:
        try:
            cursor = max(cursor, int(last_event_id))
        except ValueError:
            pass

    async def event_generator():
        async for event in event_service.subscribe_run_events(
            run_id,
            after_seq=cursor,
            disconnect_check=request.is_disconnected,
        ):
            yield f"id: {event['seq']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _to_response(run) -> AgentRunResponse:
    # ``run.steps`` is a lazy relationship. After ``start_run_background``
    # commits the row, the ORM object may be detached from the session —
    # accessing ``.steps`` would then raise MissingGreenlet. Use
    # ``getattr`` with a lazy-load-safe fallback.
    try:
        raw_steps = list(run.steps or [])
    except Exception:
        raw_steps = []
    steps = [
        AgentStepOut(
            index=s.index,
            thought=s.thought,
            tool=s.tool,
            arguments=_loads(s.arguments_json),
            observation=s.observation,
            error=s.error,
            created_at=s.created_at,
        )
        for s in raw_steps
    ]
    return AgentRunResponse(
        id=run.id,
        project_id=run.project_id,
        goal=run.goal,
        status=run.status,
        cancel_requested=bool(getattr(run, "cancel_requested", False)),
        execution_mode=run.execution_mode,
        answer=run.answer,
        step_count=run.step_count,
        approval_request_id=run.approval_request_id,
        started_at=run.started_at,
        finished_at=run.finished_at,
        work_item_id=run.work_item_id,
        repository_id=run.repository_id,
        executor_user_id=run.executor_user_id,
        input_version=run.input_version,
        attempt=run.attempt,
        retry_of=run.retry_of,
        created_at=run.created_at,
        steps=steps,
    )


@router.post("/runs/{run_id}/cancel")
async def cancel_agent_run_endpoint(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """请求取消执行中的 Agent Run（R16/R20）。"""
    service = AgentService(db)
    run = await service.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    await ensure_run_visible(db, current_user, run)
    if run.user_id != current_user.id and run.project_id is not None:
        await ensure_project_permission(
            db, current_user, run.project_id,
            PermissionResource.code_agent, PermissionAction.edit,
        )
    run = await service.cancel_run(run_id, current_user)
    await commit_and_publish_run_events(db)
    outcome_requested = bool(getattr(run, "cancel_requested", False))
    status_value = (
        "cancel_requested"
        if outcome_requested and run.status not in {"completed", "failed", "cancelled"}
        else run.status
    )
    return {
        "run_id": str(run_id), "status": status_value,
        "cancel_requested": outcome_requested,
    }


@router.post("/runs/{run_id}/retry")
async def retry_agent_run_endpoint(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """在许可范围内重试失败的 Agent 运行（R17/R20）。"""
    from app.execution.retry import retry_failed_job
    from app.work_items.access import WorkItemPrincipal

    service = AgentService(db)
    run = await service.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    await ensure_run_visible(db, current_user, run)

    from sqlalchemy import select
    from app.models.execution_job import ExecutionJob

    job_id = await db.scalar(
        select(ExecutionJob.id)
        .where(ExecutionJob.agent_run_id == run.id)
        .order_by(ExecutionJob.created_at.desc())
        .limit(1)
    )
    if job_id is None:
        raise HTTPException(status_code=409, detail="此运行没有可重试的持久任务")

    result = await retry_failed_job(
        db,
        WorkItemPrincipal.from_request(current_user),
        job_id=job_id,
        auto=False,
    )
    return {"run_id": str(run_id), **result}


def _loads(raw: str | None):
    import json

    if not raw:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
