"""Request/response schemas for the coding-agent (ACP) endpoints."""

from __future__ import annotations

import datetime as _dt
import uuid

from pydantic import BaseModel, ConfigDict, Field


class CodingAgentRunRequest(BaseModel):
    repository_id: uuid.UUID = Field(..., description="目标仓库（已配置 GitHub URL 或本地目录）")
    agent_name: str | None = Field(None, description="使用的 coding agent 名称；留空取默认")
    prompt: str = Field(..., min_length=1, max_length=20000, description="交给 coding agent 的编码任务")
    project_id: uuid.UUID | None = Field(None, description="关联项目（可选，用于审计归属）")
    work_item_id: uuid.UUID | None = Field(None, description="关联事项（须属于项目）")
    timeout_seconds: int | None = Field(
        None, ge=60, le=14400, description="超时（秒）。留空取配置默认值。"
    )
    operation_id: uuid.UUID | None = Field(
        None, description="可选幂等操作键，用于请求重放去重"
    )


class CodingAgentRunEventOut(BaseModel):
    seq: int
    kind: str
    payload: dict | None = None
    created_at: _dt.datetime

    model_config = ConfigDict(from_attributes=True)


class CodingAgentRunResponse(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    work_item_id: uuid.UUID | None = None
    parent_run_id: uuid.UUID | None = None
    user_id: uuid.UUID
    agent_name: str
    prompt: str
    base_revision: str | None = None
    status: str
    cancel_requested: bool = False
    summary: str | None = None
    diff: str | None = None
    changed_files: list[str] | None = None
    error: str | None = None
    timeout_seconds: int | None = None
    started_at: _dt.datetime | None = None
    finished_at: _dt.datetime | None = None
    created_at: _dt.datetime
    updated_at: _dt.datetime
    events: list[CodingAgentRunEventOut] = []

    model_config = ConfigDict(from_attributes=True)


class CodingAgentRunListResponse(BaseModel):
    items: list[CodingAgentRunResponse]
    total: int


class AgentInfo(BaseModel):
    name: str
    transport: str
    enabled: bool
    default: bool
