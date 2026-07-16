"""Workflow transition schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.workflow import WorkflowEntityType


class WorkflowTransitionCreate(BaseModel):
    project_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    entity_type: WorkflowEntityType
    name: str
    from_status: str
    to_status: str
    role_required: str | None = None
    guard_description: str | None = None
    automation_hint: str | None = None
    sort_order: int = 0
    is_active: bool = True
    node_color: str | None = None
    node_position_x: int | None = None
    node_position_y: int | None = None
    is_terminal: bool = False


class WorkflowTransitionUpdate(BaseModel):
    name: str | None = None
    from_status: str | None = None
    to_status: str | None = None
    role_required: str | None = None
    guard_description: str | None = None
    automation_hint: str | None = None
    sort_order: int | None = None
    is_active: bool | None = None
    node_color: str | None = None
    node_position_x: int | None = None
    node_position_y: int | None = None
    is_terminal: bool | None = None


class WorkflowTransitionResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    entity_type: WorkflowEntityType
    name: str
    from_status: str
    to_status: str
    role_required: str | None = None
    guard_description: str | None = None
    automation_hint: str | None = None
    sort_order: int
    is_active: bool
    node_color: str | None = None
    node_position_x: int | None = None
    node_position_y: int | None = None
    is_terminal: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WorkflowTemplateRequest(BaseModel):
    project_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    entity_type: WorkflowEntityType


class WorkflowNode(BaseModel):
    """A status node in the workflow graph (for visualization)."""
    status: str
    is_entry: bool = False
    is_terminal: bool = False
    color: str | None = None
    position_x: int | None = None
    position_y: int | None = None
    incoming: list[str] = []
    outgoing: list[str] = []


class WorkflowEdge(BaseModel):
    from_status: str
    to_status: str
    name: str
    role_required: str | None = None
    guard_description: str | None = None
    is_active: bool = True


class WorkflowGraph(BaseModel):
    """Workflow graph: nodes (statuses) + edges (transitions). Frontend renders
    this directly as a directed graph in the workflow designer."""
    project_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    entity_type: WorkflowEntityType
    nodes: list[WorkflowNode]
    edges: list[WorkflowEdge]
