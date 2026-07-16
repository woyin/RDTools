"""Project overview + team-link schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.team import TeamRole


class TeamLinkCreate(BaseModel):
    team_id: uuid.UUID
    role: TeamRole = TeamRole.member


class TeamLinkResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    team_id: uuid.UUID
    role: TeamRole
    team_name: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SprintProgressItem(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    total_items: int = 0
    done_items: int = 0


class ProjectOverview(BaseModel):
    project_id: uuid.UUID
    work_item_counts: dict[str, int]
    requirement_count: int
    sprint_count: int
    open_milestone_count: int
    member_count: int
    repository_count: int
    pending_approval_count: int
    active_sprints: list[SprintProgressItem]
