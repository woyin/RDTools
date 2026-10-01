"""Project Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models.project import ProjectStatus


class ProjectCreate(BaseModel):
    name: str
    key: str | None = None
    description: str | None = None
    status: ProjectStatus = ProjectStatus.active
    portfolio_id: uuid.UUID | None = None
    working_days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    block_on_dependencies: bool = False

    @field_validator("working_days")
    @classmethod
    def validate_working_days(cls, value: list[int]) -> list[int]:
        return _validated_working_days(value)


class ProjectUpdate(BaseModel):
    name: str | None = None
    # JR-M01: renamable while the project has no work items — the service
    # answers 409 once item keys would be orphaned.
    key: str | None = None
    description: str | None = None
    status: ProjectStatus | None = None
    portfolio_id: uuid.UUID | None = None
    working_days: list[int] | None = None
    block_on_dependencies: bool | None = None

    @field_validator("working_days")
    @classmethod
    def validate_working_days(cls, value: list[int] | None) -> list[int] | None:
        return _validated_working_days(value) if value is not None else None


def _validated_working_days(value: list[int]) -> list[int]:
    if not value or len(value) > 7:
        raise ValueError("working_days must contain one to seven weekdays")
    if len(set(value)) != len(value):
        raise ValueError("working_days cannot contain duplicates")
    if any(day < 0 or day > 6 for day in value):
        raise ValueError("working_days values must be between 0 and 6")
    return sorted(value)


class ProjectResponse(BaseModel):
    id: uuid.UUID
    name: str
    key: str
    description: str | None = None
    status: ProjectStatus
    owner_id: uuid.UUID
    portfolio_id: uuid.UUID | None = None
    working_days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    block_on_dependencies: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
