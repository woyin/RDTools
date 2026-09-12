"""Workspace aggregation response schemas (A24)."""

from pydantic import BaseModel


class QueueItem(BaseModel):
    """One actionable object reference; shape varies by category."""

    id: str
    title: str | None = None
    status: str | None = None
    type: str | None = None
    priority: str | None = None
    project_id: str | None = None
    test_type: str | None = None
    entity_type: str | None = None
    goal: str | None = None
    error_code: str | None = None
    created_at: str | None = None


class WorkspaceCategory(BaseModel):
    total: int
    items: list[QueueItem]


class WorkspaceSummary(BaseModel):
    as_of: str
    categories: dict[str, WorkspaceCategory]
