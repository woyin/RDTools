"""Work item API schemas."""

import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, Field, FiniteFloat, field_validator, model_validator

from app.models.work_item import (
    IntakeSourceType,
    WorkItemLinkType,
    WorkItemPriority,
    WorkItemResolution,
    WorkItemType,
)

NonNegativeHours = Annotated[FiniteFloat, Field(ge=0)]


class IntakeCreate(BaseModel):
    raw_text: str
    source_type: IntakeSourceType = IntakeSourceType.pasted_text
    source_url: str | None = None
    source_reference: str | None = None
    portfolio_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None


class AcceptanceItem(BaseModel):
    """One structured acceptance checklist entry (stable id per entry)."""

    id: str | None = None
    text: str = Field(min_length=1)


class ClarificationQuestion(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    question: str = Field(min_length=1, max_length=2000)
    answer: str | None = Field(default=None, max_length=4000)
    required: bool = True


class WorkItemCreate(BaseModel):
    title: str
    description: str | None = None
    type: WorkItemType = WorkItemType.requirement
    status: str = "needs_triage"
    priority: WorkItemPriority = WorkItemPriority.medium
    portfolio_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    acceptance_criteria: str | None = None
    risk: str | None = None
    tags: str | None = None  # JR-M03: deprecated, kept one version; prefer labels
    due_date: date | None = None
    source_summary: str | None = None
    start_date: date | None = None
    original_estimate: NonNegativeHours | None = None
    remaining_estimate: NonNegativeHours | None = None
    completion_percentage: float = 0.0
    # JR-M03: planning fields.
    story_points: float | None = Field(default=None, ge=0)
    resolution: WorkItemResolution | None = None
    labels: list[str] | None = None
    # R05: executable task brief (all optional; ideas may omit everything).
    execution_constraints: str | None = None
    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list)
    target_repository_id: uuid.UUID | None = None
    acceptance_items: list[AcceptanceItem] | None = None
    # JR-M08: requirement merge — original requirement type and value fields
    # live on the work item itself.
    requirement_kind: str | None = Field(default=None, max_length=50)
    business_value: str | None = None
    value_outcome: str | None = Field(default=None, max_length=255)
    value_metric: str | None = Field(default=None, max_length=255)
    stakeholder: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def validate_planning_dates(self) -> "WorkItemCreate":
        if (
            self.start_date is not None
            and self.due_date is not None
            and self.start_date > self.due_date
        ):
            raise ValueError("开始日期不能晚于截止日期")
        return self


class WorkItemUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    type: WorkItemType | None = None
    status: str | None = None
    priority: WorkItemPriority | None = None
    portfolio_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    acceptance_criteria: str | None = None
    risk: str | None = None
    tags: str | None = None  # JR-M03: deprecated, kept one version; prefer labels
    due_date: date | None = None
    source_summary: str | None = None
    start_date: date | None = None
    original_estimate: NonNegativeHours | None = None
    remaining_estimate: NonNegativeHours | None = None
    completion_percentage: float | None = None
    # JR-M03: planning fields.
    story_points: float | None = Field(default=None, ge=0)
    resolution: WorkItemResolution | None = None
    labels: list[str] | None = None
    execution_constraints: str | None = None
    clarification_questions: list[ClarificationQuestion] | None = None
    target_repository_id: uuid.UUID | None = None
    acceptance_items: list[AcceptanceItem] | None = None
    # JR-M08: requirement merge — original requirement type and value fields.
    requirement_kind: str | None = Field(default=None, max_length=50)
    business_value: str | None = None
    value_outcome: str | None = Field(default=None, max_length=255)
    value_metric: str | None = Field(default=None, max_length=255)
    stakeholder: str | None = Field(default=None, max_length=255)
    # Optional during the public API compatibility window; RDTools clients
    # should always send the revision they read before changing status.
    expected_revision: int | None = Field(default=None, ge=1)


class WorkItemStatusUpdate(BaseModel):
    status: str
    expected_revision: int | None = Field(default=None, ge=1)


class WorkItemRankRequest(BaseModel):
    """JR-M04: fractional-index backlog placement (exactly one anchor)."""

    before_id: uuid.UUID | None = None
    after_id: uuid.UUID | None = None
    expected_revision: int | None = Field(default=None, ge=1)


class WorkItemTransitionTarget(BaseModel):
    """JR-W01: one reachable target status for the current user."""

    to_status: str
    to_category: str
    source: str


class WorkItemTransitionsResponse(BaseModel):
    """JR-W01: current status category + reachable targets."""

    work_item_id: uuid.UUID
    current_status: str
    current_category: str
    transitions: list[WorkItemTransitionTarget]


class WorkItemSprintBrief(BaseModel):
    """JR-M09: the planning/active sprint the item currently belongs to."""

    id: uuid.UUID
    name: str
    status: str

    model_config = {"from_attributes": True}


class WorkItemResponse(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None = None
    type: WorkItemType
    status: str
    revision: int
    priority: WorkItemPriority
    portfolio_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    reporter_id: uuid.UUID | None = None
    key: str | None = None
    canonical_key: str | None = None
    number: int | None = None
    # JR-M04: fractional-index backlog rank (None = no project / unranked).
    rank: str | None = None
    acceptance_criteria: str | None = None
    acceptance_items: list[AcceptanceItem] | None = None
    execution_constraints: str | None = None
    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list)
    risk: str | None = None
    tags: str | None = None  # JR-M03: deprecated, kept one version; prefer labels
    due_date: date | None = None
    source_summary: str | None = None
    start_date: date | None = None
    original_estimate: NonNegativeHours | None = None
    remaining_estimate: NonNegativeHours | None = None
    completion_percentage: float = 0.0
    # JR-M03: planning fields (labels serialized as name strings).
    story_points: float | None = None
    resolution: WorkItemResolution | None = None
    labels: list[str] = Field(default_factory=list)
    # JR-M08: requirement merge — original requirement type and value fields.
    requirement_kind: str | None = None
    business_value: str | None = None
    value_outcome: str | None = None
    value_metric: str | None = None
    stakeholder: str | None = None
    # JR-M09: current planning/active sprint membership (None otherwise).
    sprint: WorkItemSprintBrief | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("labels", mode="before")
    @classmethod
    def _labels_to_names(cls, value: object) -> object:
        """Accept ORM Label objects (from_attributes) or plain strings."""

        if value is None:
            return []
        if isinstance(value, (str, dict)):
            return value
        if not isinstance(value, (list, tuple)):
            return value
        return [getattr(entry, "name", entry) for entry in value]

    model_config = {"from_attributes": True, "use_enum_values": True}


class IntakeResponse(BaseModel):
    intake_id: uuid.UUID
    work_item: WorkItemResponse
    ai_suggestion: dict | str
    degraded: bool = False


class IntakePreviewResponse(BaseModel):
    ai_suggestion: dict | str
    degraded: bool = False


class IntakeImportItem(BaseModel):
    raw_text: str
    source_reference: str | None = None


class IntakeImportFailure(BaseModel):
    index: int
    raw_text: str
    reason: str


class IntakeImportRequest(BaseModel):
    items: list[IntakeImportItem]
    source_type: IntakeSourceType = IntakeSourceType.pasted_text
    portfolio_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None


class IntakeImportResponse(BaseModel):
    created: list[WorkItemResponse]
    failed: list[IntakeImportFailure]


# --- Bulk operation schemas ---


class BulkCreateItem(BaseModel):
    title: str
    description: str | None = None
    type: WorkItemType = WorkItemType.task
    priority: WorkItemPriority = WorkItemPriority.medium
    owner_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    tags: str | None = None


class BulkUpdateItem(BaseModel):
    id: uuid.UUID
    title: str | None = None
    description: str | None = None
    type: WorkItemType | None = None
    status: str | None = None
    priority: WorkItemPriority | None = None
    owner_id: uuid.UUID | None = None
    tags: str | None = None
    due_date: date | None = None
    start_date: date | None = None
    original_estimate: float | None = None
    remaining_estimate: float | None = None
    completion_percentage: float | None = None
    expected_revision: int | None = Field(default=None, ge=1)


class BulkDeleteItem(BaseModel):
    id: uuid.UUID


class BulkOperationRequest(BaseModel):
    project_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    portfolio_id: uuid.UUID | None = None
    create: list[BulkCreateItem] | None = None
    update: list[BulkUpdateItem] | None = None
    delete: list[BulkDeleteItem] | None = None


class BulkStatusUpdateRequest(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1)
    status: str
    expected_revisions: dict[uuid.UUID, Annotated[int, Field(ge=1)]] | None = None


class BulkEditRequest(BaseModel):
    """JR-U07: atomic bulk edit driven from search results.

    Either every item is edited or nothing changes. ``status`` reuses the
    governed batch transition path; the remaining fields are applied after a
    full per-item preflight. ``fix_version`` is intentionally absent — the
    model has no such column (see execution log JR-U07).
    """

    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    expected_revisions: dict[uuid.UUID, Annotated[int, Field(ge=1)]] | None = None
    status: str | None = None
    owner_id: uuid.UUID | None = None
    priority: WorkItemPriority | None = None
    labels_add: list[str] | None = None
    labels_remove: list[str] | None = None
    sprint_id: uuid.UUID | None = None
    component_id: uuid.UUID | None = None

    @field_validator("labels_add", "labels_remove")
    @classmethod
    def _strip_labels(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return [name for name in (token.strip() for token in value) if name]


class BulkOperationResponse(BaseModel):
    created: list[WorkItemResponse] = []
    updated: list[WorkItemResponse] = []
    deleted: list[uuid.UUID] = []
    errors: list[dict] = []


class IntakeDraftCreate(BaseModel):
    """Persisted intake preview: raw source + project (D09)."""

    project_id: uuid.UUID
    raw_text: str = Field(min_length=1)
    source_type: IntakeSourceType = IntakeSourceType.pasted_text
    source_url: str | None = None
    source_reference: str | None = None
    source_work_item_id: uuid.UUID | None = None


class IntakeDraftBatchCreate(BaseModel):
    """Generate several persisted, reviewable intake drafts from one source."""

    project_id: uuid.UUID
    raw_text: str = Field(min_length=1, max_length=50_000)
    source_type: IntakeSourceType = IntakeSourceType.pasted_text
    source_url: str | None = None
    source_reference: str | None = None


class IntakeDraftBatchAdoptItem(BaseModel):
    draft_id: uuid.UUID
    expected_revision: int = Field(ge=1)
    operation_id: str = Field(min_length=1, max_length=100)


class IntakeDraftBatchAdoptRequest(BaseModel):
    items: list[IntakeDraftBatchAdoptItem] = Field(min_length=1, max_length=50)

    @field_validator("items")
    @classmethod
    def unique_drafts(cls, items: list[IntakeDraftBatchAdoptItem]):
        ids = [item.draft_id for item in items]
        if len(ids) != len(set(ids)):
            raise ValueError("同一草稿只能在批量采纳中出现一次")
        return items


class IntakeDraftAdoptRequest(BaseModel):
    model_config = {"extra": "forbid"}

    expected_revision: int = Field(ge=1)
    operation_id: str | None = Field(default=None, max_length=100)


# ---------------------------------------------------------------------------
# JR-U01: work item links (blocks / duplicates / relates_to).
# ---------------------------------------------------------------------------


class WorkItemLinkCreate(BaseModel):
    link_type: WorkItemLinkType
    target_id: uuid.UUID


class WorkItemLinkItemBrief(BaseModel):
    """The endpoint item of a link, in permalink-friendly form."""

    id: uuid.UUID
    key: str | None = None
    title: str
    status: str
    type: WorkItemType

    model_config = {"from_attributes": True}


class WorkItemLinkResponse(BaseModel):
    id: uuid.UUID
    link_type: WorkItemLinkType
    source_id: uuid.UUID
    target_id: uuid.UUID
    # "outgoing" when the requested item is the link source, "incoming" otherwise.
    direction: str
    source: WorkItemLinkItemBrief
    target: WorkItemLinkItemBrief
    # For a canonical blocks edge, expose the blocker category so clients can
    # show unresolved risk without inferring completion from a status name.
    blocker_done: bool | None = None
    created_at: datetime


class BoardColumn(BaseModel):
    """JR-U03: one kanban column (bucket) with its member statuses."""

    key: str
    label: str
    statuses: list[str] = Field(default_factory=list)
    wip_limit: int | None = None


class ProjectBoardSprint(BaseModel):
    id: uuid.UUID
    name: str


class ProjectBoardResponse(BaseModel):
    """JR-U03: project kanban board payload.

    ``mode`` is ``sprint`` when the project has an active sprint (board shows
    that sprint's items) or ``backlog`` otherwise (all unfinished items).
    """

    project_id: uuid.UUID
    project_key: str
    mode: str
    sprint: ProjectBoardSprint | None = None
    columns: list[BoardColumn] = Field(default_factory=list)
    unmapped_statuses: list[dict[str, str]] = Field(default_factory=list)
    items: list[WorkItemResponse] = Field(default_factory=list)
    epic_titles: dict[str, str] = Field(default_factory=dict)
    users: dict[str, str] = Field(default_factory=dict)
