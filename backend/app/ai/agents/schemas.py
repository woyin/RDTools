"""Request/response schemas for the Agent API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AgentRunRequest(BaseModel):
    operation_id: str | None = Field(None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_.:-]+$", description="持久执行的稳定请求键；同键异输入返回 409")
    execution_mode: Literal["auto", "durable"] = "auto"
    goal: str = Field(..., description="Agent 要完成的目标，例如：分析并拆解这条需求")
    project_id: uuid.UUID | None = Field(
        None, description="关联项目（可选，用于上下文与审计归属）"
    )
    context: str | None = Field(None, description="额外背景上下文（可选）")
    max_steps: int = Field(8, ge=1, le=20)
    # R03: delivery lineage — both must belong to project_id when given.
    work_item_id: uuid.UUID | None = Field(None, description="关联事项（须属于 project_id）")
    repository_id: uuid.UUID | None = Field(None, description="关联仓库（须属于 project_id）")


class AgentStepOut(BaseModel):
    index: int
    thought: str | None = None
    tool: str | None = None
    arguments: dict | None = None
    observation: str | None = None
    error: str | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class AgentRunResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None = None
    goal: str
    status: str
    cancel_requested: bool = False
    execution_mode: str = "legacy"
    answer: str | None = None
    step_count: int = 0
    approval_request_id: uuid.UUID | None = None
    error_code: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    # R02: delivery lineage and execution identity (null on legacy runs).
    work_item_id: uuid.UUID | None = None
    repository_id: uuid.UUID | None = None
    executor_user_id: uuid.UUID | None = None
    input_version: str | None = None
    attempt: int = 1
    retry_of: uuid.UUID | None = None
    created_at: datetime
    steps: list[AgentStepOut] = []

    model_config = {"from_attributes": True}


class AgentRunListResponse(BaseModel):
    items: list[AgentRunResponse]
    total: int
