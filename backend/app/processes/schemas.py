"""Development process Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.process import ProcessMethodology, ProcessStageType, ProcessStatus


class ProcessStageCreate(BaseModel):
    name: str
    stage_type: ProcessStageType = ProcessStageType.custom
    description: str | None = None
    entry_criteria: str | None = None
    exit_criteria: str | None = None
    wip_limit: int | None = None
    sort_order: int = 0


class ProcessStageUpdate(BaseModel):
    name: str | None = None
    stage_type: ProcessStageType | None = None
    description: str | None = None
    entry_criteria: str | None = None
    exit_criteria: str | None = None
    wip_limit: int | None = None
    sort_order: int | None = None


class ProcessStageResponse(BaseModel):
    id: uuid.UUID
    process_id: uuid.UUID
    name: str
    stage_type: ProcessStageType
    description: str | None = None
    entry_criteria: str | None = None
    exit_criteria: str | None = None
    wip_limit: int | None = None
    sort_order: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ProcessCreate(BaseModel):
    project_id: uuid.UUID
    name: str
    methodology: ProcessMethodology = ProcessMethodology.scrum
    description: str | None = None
    policy: str | None = None
    stages: list[ProcessStageCreate] = Field(default_factory=list)


class ProcessUpdate(BaseModel):
    name: str | None = None
    methodology: ProcessMethodology | None = None
    status: ProcessStatus | None = None
    description: str | None = None
    policy: str | None = None


class ProcessResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    methodology: ProcessMethodology
    status: ProcessStatus
    description: str | None = None
    policy: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ProcessDetailResponse(ProcessResponse):
    stages: list[ProcessStageResponse] = Field(default_factory=list)


class ProcessTemplateRequest(BaseModel):
    project_id: uuid.UUID
    methodology: ProcessMethodology
    name: str | None = None
