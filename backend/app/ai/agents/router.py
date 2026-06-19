"""Agent HTTP endpoints.

* ``POST /api/v1/ai/agents/run``   — start a new agent run (blocking until done
  or until an approval is required).
* ``GET  /api/v1/ai/agents/runs``  — list runs (optionally filtered by project).
* ``GET  /api/v1/ai/agents/runs/{id}`` — get a single run with all its steps.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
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

router = APIRouter(prefix="/ai/agents", tags=["AI Agent"])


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
    service = AgentService(db)
    run = await service.start_run(
        user=current_user,
        goal=request.goal,
        project_id=request.project_id,
        context=request.context,
        max_steps=request.max_steps,
    )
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
    return _to_response(run)


def _to_response(run) -> AgentRunResponse:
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
        for s in (run.steps or [])
    ]
    return AgentRunResponse(
        id=run.id,
        project_id=run.project_id,
        goal=run.goal,
        status=run.status,
        answer=run.answer,
        step_count=run.step_count,
        approval_request_id=run.approval_request_id,
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
        steps=steps,
    )


def _loads(raw: str | None):
    import json

    if not raw:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
