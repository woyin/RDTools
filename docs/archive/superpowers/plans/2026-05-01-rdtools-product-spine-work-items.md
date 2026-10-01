# RDTools Product Spine and Work Items Implementation Plan

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the first productization slice from the design spec: product line/customer portfolios, first-class teams, project ownership, unified work items, intake sources, AI clarification, workflow navigation, workspace, and work item pool.

**Architecture:** Add new SQLAlchemy models beside the existing project, requirement, issue, test, and release models rather than rewriting them. Expose focused FastAPI routers for portfolios, teams, and work items, then add React pages that consume those APIs while preserving existing modules as compatibility views.

**Tech Stack:** FastAPI, SQLAlchemy async ORM, Pydantic v2, SQLite/PostgreSQL-compatible GUID type, React 19, Vite, Tailwind CSS 4, Axios, pytest.

---

## Scope Boundary

This plan implements the foundation required by `docs/superpowers/specs/2026-05-01-rdtools-productization-design.md`.

Included:

- `Portfolio` as the internal object for product line/customer.
- First-class `Team`, `TeamMember`, and `ProjectTeam` models.
- `Project.portfolio_id` and project-team assignment.
- `WorkItem` as the unified model for requirements, bugs, changes, tasks, ideas, decision follow-ups, and technical debt.
- `IntakeSource` to preserve raw incoming source text and source metadata.
- Work item CRUD, filtering, status transition, intake, and AI clarification APIs.
- Frontend API client additions.
- New workflow navigation groups.
- New Workspace and Work Items pages.
- Tests for work item creation, filtering, degraded AI behavior, and status transition validation.

Deferred to follow-up plans:

- Deep migration of existing `Requirement` and `Issue` storage into `WorkItem`.
- Test case and test run schema migration from `requirement_id` to `work_item_id`.
- Release item schema migration from generic `reference_id` to typed `work_item_id`.
- Full permissions by portfolio/team/project.
- Deep reporting and commercial product packaging.

## File Structure

Backend files:

- Create `backend/app/models/portfolio.py`: portfolio/customer/product-line model.
- Create `backend/app/models/work_item.py`: work item, intake source, enums, and work item links.
- Modify `backend/app/models/team.py`: add first-class team, team member, and project team models while preserving `ProjectMember`.
- Modify `backend/app/models/project.py`: add `portfolio_id` and relationships.
- Modify `backend/app/models/__init__.py`: import and export new models.
- Create `backend/app/portfolios/schemas.py`: portfolio Pydantic models.
- Create `backend/app/portfolios/router.py`: portfolio CRUD.
- Create `backend/app/portfolios/__init__.py`.
- Create `backend/app/work_items/schemas.py`: work item and intake schemas.
- Create `backend/app/work_items/service.py`: AI clarification and transition helpers.
- Create `backend/app/work_items/router.py`: work item API.
- Create `backend/app/work_items/__init__.py`.
- Modify `backend/app/main.py`: register portfolio and work item routers.
- Modify `backend/app/ai/service.py`: add structured work item clarification method.
- Create `backend/tests/test_work_items.py`: backend behavior coverage.

Frontend files:

- Modify `frontend/src/api/client.js`: add portfolio, organization, and work item API clients.
- Modify `frontend/src/layouts/MainLayout.jsx`: group navigation by workflow.
- Modify `frontend/src/App.jsx`: route workspace and work item pool pages.
- Create `frontend/src/pages/Workspace.jsx`: daily landing page.
- Create `frontend/src/pages/WorkItems.jsx`: intake, list, board, and detail drawer.

## Task 1: Add Product Spine and Work Item Models

**Files:**
- Create: `backend/app/models/portfolio.py`
- Create: `backend/app/models/work_item.py`
- Modify: `backend/app/models/team.py`
- Modify: `backend/app/models/project.py`
- Modify: `backend/app/models/__init__.py`
- Test: `backend/tests/test_work_items.py`

- [ ] **Step 1: Write model import smoke test**

Add this test to `backend/tests/test_work_items.py`:

```python
"""Work item product spine tests."""

from app.models.portfolio import Portfolio, PortfolioStatus
from app.models.team import ProjectTeam, Team, TeamMember, TeamRole
from app.models.work_item import IntakeSource, IntakeSourceType, WorkItem, WorkItemStatus, WorkItemType


def test_product_spine_models_import() -> None:
    assert Portfolio.__tablename__ == "portfolios"
    assert Team.__tablename__ == "teams"
    assert TeamMember.__tablename__ == "team_members"
    assert ProjectTeam.__tablename__ == "project_teams"
    assert WorkItem.__tablename__ == "work_items"
    assert IntakeSource.__tablename__ == "intake_sources"
    assert PortfolioStatus.active.value == "active"
    assert TeamRole.member.value == "member"
    assert WorkItemType.requirement.value == "requirement"
    assert WorkItemStatus.needs_triage.value == "needs_triage"
    assert IntakeSourceType.pasted_text.value == "pasted_text"
```

- [ ] **Step 2: Run the model import test and verify it fails**

Run:

```bash
cd backend
uv run pytest tests/test_work_items.py::test_product_spine_models_import -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'app.models.portfolio'`.

- [ ] **Step 3: Create portfolio model**

Create `backend/app/models/portfolio.py`:

```python
"""Portfolio model for product lines and customers."""

from __future__ import annotations

import enum
from typing import TYPE_CHECKING

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.team import Team
    from app.models.work_item import WorkItem


class PortfolioStatus(str, enum.Enum):
    active = "active"
    archived = "archived"


class Portfolio(BaseModelMixin, Base):
    __tablename__ = "portfolios"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default=PortfolioStatus.active.value)

    projects: Mapped[list["Project"]] = relationship(back_populates="portfolio", lazy="selectin")
    teams: Mapped[list["Team"]] = relationship(back_populates="portfolio", lazy="selectin")
    work_items: Mapped[list["WorkItem"]] = relationship(back_populates="portfolio", lazy="selectin")
```

- [ ] **Step 4: Extend team model without removing existing project membership**

Modify `backend/app/models/team.py` to keep the existing `MemberRole` and `ProjectMember`, and add these definitions above `ProjectMember`:

```python
class TeamRole(str, enum.Enum):
    owner = "owner"
    admin = "admin"
    member = "member"
    viewer = "viewer"


class TeamStatus(str, enum.Enum):
    active = "active"
    archived = "archived"


class Team(BaseModelMixin, Base):
    __tablename__ = "teams"

    portfolio_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("portfolios.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default=TeamStatus.active.value)

    portfolio: Mapped["Portfolio | None"] = relationship(back_populates="teams", lazy="selectin")
    members: Mapped[list["TeamMember"]] = relationship(
        back_populates="team", lazy="selectin", cascade="all, delete-orphan"
    )
    project_links: Mapped[list["ProjectTeam"]] = relationship(
        back_populates="team", lazy="selectin", cascade="all, delete-orphan"
    )


class TeamMember(BaseModelMixin, Base):
    __tablename__ = "team_members"
    __table_args__ = (
        UniqueConstraint("team_id", "user_id", name="uq_team_member"),
    )

    team_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("teams.id"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(50), default=TeamRole.member.value)

    team: Mapped["Team"] = relationship(back_populates="members", lazy="selectin")
    user: Mapped["User"] = relationship(lazy="selectin")


class ProjectTeam(BaseModelMixin, Base):
    __tablename__ = "project_teams"
    __table_args__ = (
        UniqueConstraint("project_id", "team_id", name="uq_project_team"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    team_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("teams.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(50), default=TeamRole.member.value)

    project: Mapped["Project"] = relationship(back_populates="team_links", lazy="selectin")
    team: Mapped["Team"] = relationship(back_populates="project_links", lazy="selectin")
```

Add the following imports under the existing `TYPE_CHECKING` block:

```python
    from app.models.portfolio import Portfolio
```

- [ ] **Step 5: Create work item model**

Create `backend/app/models/work_item.py`:

```python
"""Unified work item and intake source models."""

from __future__ import annotations

import enum
import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.portfolio import Portfolio
    from app.models.project import Project
    from app.models.team import Team
    from app.models.user import User


class WorkItemType(str, enum.Enum):
    requirement = "requirement"
    bug = "bug"
    change = "change"
    task = "task"
    idea = "idea"
    decision_follow_up = "decision_follow_up"
    technical_debt = "technical_debt"


class WorkItemStatus(str, enum.Enum):
    needs_triage = "needs_triage"
    needs_review = "needs_review"
    ready_for_planning = "ready_for_planning"
    in_progress = "in_progress"
    needs_validation = "needs_validation"
    done = "done"
    closed = "closed"


class WorkItemPriority(str, enum.Enum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"


class IntakeSourceType(str, enum.Enum):
    manual = "manual"
    pasted_text = "pasted_text"
    meeting_note = "meeting_note"
    chat_excerpt = "chat_excerpt"
    git_reference = "git_reference"
    external_issue = "external_issue"
    customer_feedback = "customer_feedback"


class WorkItemLinkType(str, enum.Enum):
    blocks = "blocks"
    blocked_by = "blocked_by"
    duplicates = "duplicates"
    relates_to = "relates_to"


class WorkItem(BaseModelMixin, Base):
    __tablename__ = "work_items"

    portfolio_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("portfolios.id"), nullable=True, index=True
    )
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("teams.id"), nullable=True, index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    type: Mapped[str] = mapped_column(String(50), default=WorkItemType.requirement.value, index=True)
    status: Mapped[str] = mapped_column(String(50), default=WorkItemStatus.needs_triage.value, index=True)
    priority: Mapped[str] = mapped_column(String(50), default=WorkItemPriority.medium.value, index=True)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id"), nullable=True, index=True)
    reporter_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id"), nullable=True)
    acceptance_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_summary: Mapped[str | None] = mapped_column(String(500), nullable=True)

    portfolio: Mapped["Portfolio | None"] = relationship(back_populates="work_items", lazy="selectin")
    team: Mapped["Team | None"] = relationship(lazy="selectin")
    project: Mapped["Project | None"] = relationship(back_populates="work_items", lazy="selectin")
    parent: Mapped["WorkItem | None"] = relationship(
        back_populates="children", remote_side="WorkItem.id", lazy="selectin"
    )
    children: Mapped[list["WorkItem"]] = relationship(back_populates="parent", lazy="selectin")
    owner: Mapped["User | None"] = relationship(foreign_keys=[owner_id], lazy="selectin")
    reporter: Mapped["User | None"] = relationship(foreign_keys=[reporter_id], lazy="selectin")
    intake_sources: Mapped[list["IntakeSource"]] = relationship(
        back_populates="work_item", lazy="selectin", cascade="all, delete-orphan"
    )


class IntakeSource(BaseModelMixin, Base):
    __tablename__ = "intake_sources"

    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    source_type: Mapped[str] = mapped_column(String(50), default=IntakeSourceType.manual.value, index=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    source_reference: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id"), nullable=True)
    ai_suggestion: Mapped[str | None] = mapped_column(Text, nullable=True)

    work_item: Mapped["WorkItem | None"] = relationship(back_populates="intake_sources", lazy="selectin")
    created_by: Mapped["User | None"] = relationship(lazy="selectin")


class WorkItemLink(BaseModelMixin, Base):
    __tablename__ = "work_item_links"

    source_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("work_items.id"), nullable=False, index=True)
    target_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("work_items.id"), nullable=False, index=True)
    link_type: Mapped[str] = mapped_column(String(50), default=WorkItemLinkType.relates_to.value)
```

- [ ] **Step 6: Add portfolio and work item relationships to project**

Modify `backend/app/models/project.py`:

Add to `TYPE_CHECKING`:

```python
    from app.models.portfolio import Portfolio
    from app.models.team import ProjectTeam
    from app.models.work_item import WorkItem
```

Add this column after `owner_id`:

```python
    portfolio_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("portfolios.id"), nullable=True, index=True
    )
```

Add these relationships after `owner`:

```python
    portfolio: Mapped["Portfolio | None"] = relationship(
        back_populates="projects", lazy="selectin"
    )
    team_links: Mapped[list["ProjectTeam"]] = relationship(
        back_populates="project", lazy="selectin", cascade="all, delete-orphan"
    )
    work_items: Mapped[list["WorkItem"]] = relationship(
        back_populates="project", lazy="selectin"
    )
```

- [ ] **Step 7: Export new models**

Modify `backend/app/models/__init__.py` to import and export:

```python
from app.models.portfolio import Portfolio, PortfolioStatus
from app.models.work_item import (
    IntakeSource,
    IntakeSourceType,
    WorkItem,
    WorkItemLink,
    WorkItemLinkType,
    WorkItemPriority,
    WorkItemStatus,
    WorkItemType,
)
```

Add these names to `__all__`:

```python
    "IntakeSource",
    "IntakeSourceType",
    "Portfolio",
    "PortfolioStatus",
    "ProjectTeam",
    "Team",
    "TeamMember",
    "TeamRole",
    "TeamStatus",
    "WorkItem",
    "WorkItemLink",
    "WorkItemLinkType",
    "WorkItemPriority",
    "WorkItemStatus",
    "WorkItemType",
```

- [ ] **Step 8: Run model import test and verify it passes**

Run:

```bash
cd backend
uv run pytest tests/test_work_items.py::test_product_spine_models_import -q
```

Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add backend/app/models/portfolio.py backend/app/models/work_item.py backend/app/models/team.py backend/app/models/project.py backend/app/models/__init__.py backend/tests/test_work_items.py
git commit -m "feat: add product spine and work item models"
```

## Task 2: Add Portfolio API

**Files:**
- Create: `backend/app/portfolios/__init__.py`
- Create: `backend/app/portfolios/schemas.py`
- Create: `backend/app/portfolios/router.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_work_items.py`

- [ ] **Step 1: Write portfolio schema and router smoke test**

Append to `backend/tests/test_work_items.py`:

```python
from app.portfolios.schemas import PortfolioCreate, PortfolioResponse, PortfolioUpdate
from app.portfolios.router import router as portfolios_router


def test_portfolio_api_objects_import() -> None:
    payload = PortfolioCreate(name="Core Platform", key="CORE")
    assert payload.name == "Core Platform"
    assert payload.key == "CORE"
    assert PortfolioUpdate(status="archived").status == "archived"
    assert PortfolioResponse.model_fields["id"]
    assert portfolios_router.prefix == "/portfolios"
```

- [ ] **Step 2: Run portfolio import test and verify it fails**

Run:

```bash
cd backend
uv run pytest tests/test_work_items.py::test_portfolio_api_objects_import -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'app.portfolios'`.

- [ ] **Step 3: Create schemas**

Create `backend/app/portfolios/schemas.py`:

```python
"""Portfolio API schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.portfolio import PortfolioStatus


class PortfolioCreate(BaseModel):
    name: str
    key: str
    description: str | None = None
    status: PortfolioStatus = PortfolioStatus.active


class PortfolioUpdate(BaseModel):
    name: str | None = None
    key: str | None = None
    description: str | None = None
    status: PortfolioStatus | None = None


class PortfolioResponse(BaseModel):
    id: uuid.UUID
    name: str
    key: str
    description: str | None = None
    status: PortfolioStatus
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
```

- [ ] **Step 4: Create router**

Create `backend/app/portfolios/router.py`:

```python
"""Portfolio router for product lines and customers."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.portfolio import Portfolio
from app.models.user import User
from app.portfolios.schemas import PortfolioCreate, PortfolioResponse, PortfolioUpdate

router = APIRouter(prefix="/portfolios", tags=["产品线/客户"])


@router.get("/", response_model=list[PortfolioResponse])
async def list_portfolios(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Portfolio).order_by(Portfolio.created_at.desc()))
    return result.scalars().all()


@router.post("/", response_model=PortfolioResponse, status_code=status.HTTP_201_CREATED)
async def create_portfolio(
    data: PortfolioCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    existing = await db.execute(select(Portfolio).where(Portfolio.key == data.key))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="产品线/客户标识已存在")
    portfolio = Portfolio(**data.model_dump())
    db.add(portfolio)
    await db.flush()
    await db.refresh(portfolio)
    return portfolio


@router.get("/{portfolio_id}", response_model=PortfolioResponse)
async def get_portfolio(
    portfolio_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Portfolio).where(Portfolio.id == portfolio_id))
    portfolio = result.scalar_one_or_none()
    if not portfolio:
        raise HTTPException(status_code=404, detail="产品线/客户不存在")
    return portfolio


@router.put("/{portfolio_id}", response_model=PortfolioResponse)
async def update_portfolio(
    portfolio_id: uuid.UUID,
    data: PortfolioUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Portfolio).where(Portfolio.id == portfolio_id))
    portfolio = result.scalar_one_or_none()
    if not portfolio:
        raise HTTPException(status_code=404, detail="产品线/客户不存在")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(portfolio, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(portfolio)
    return portfolio
```

Create `backend/app/portfolios/__init__.py`:

```python
"""Portfolio module."""
```

- [ ] **Step 5: Register router**

Modify `backend/app/main.py`:

```python
from app.portfolios.router import router as portfolios_router
```

Add near other `include_router` calls:

```python
app.include_router(portfolios_router, prefix=API_PREFIX)
```

- [ ] **Step 6: Run portfolio import test and API smoke test**

Run:

```bash
cd backend
uv run pytest tests/test_work_items.py::test_portfolio_api_objects_import tests/test_api_smoke.py::test_openapi_schema_contains_full_process_tags -q
```

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add backend/app/portfolios backend/app/main.py backend/tests/test_work_items.py
git commit -m "feat: add portfolio api"
```

## Task 3: Add Work Item API and AI Clarification

**Files:**
- Create: `backend/app/work_items/__init__.py`
- Create: `backend/app/work_items/schemas.py`
- Create: `backend/app/work_items/service.py`
- Create: `backend/app/work_items/router.py`
- Modify: `backend/app/ai/service.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_work_items.py`

- [ ] **Step 1: Write service validation tests**

Append to `backend/tests/test_work_items.py`:

```python
import pytest

from app.models.work_item import WorkItemStatus
from app.work_items.service import ensure_status_transition


def test_work_item_transition_allows_forward_flow() -> None:
    ensure_status_transition(
        WorkItemStatus.needs_triage.value,
        WorkItemStatus.needs_review.value,
    )
    ensure_status_transition(
        WorkItemStatus.needs_validation.value,
        WorkItemStatus.done.value,
    )


def test_work_item_transition_rejects_done_to_in_progress() -> None:
    with pytest.raises(ValueError, match="不允许从 done 流转到 in_progress"):
        ensure_status_transition(
            WorkItemStatus.done.value,
            WorkItemStatus.in_progress.value,
        )
```

- [ ] **Step 2: Run transition tests and verify they fail**

Run:

```bash
cd backend
uv run pytest tests/test_work_items.py::test_work_item_transition_allows_forward_flow tests/test_work_items.py::test_work_item_transition_rejects_done_to_in_progress -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'app.work_items'`.

- [ ] **Step 3: Create work item schemas**

Create `backend/app/work_items/schemas.py`:

```python
"""Work item API schemas."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel

from app.models.work_item import (
    IntakeSourceType,
    WorkItemPriority,
    WorkItemStatus,
    WorkItemType,
)


class IntakeCreate(BaseModel):
    raw_text: str
    source_type: IntakeSourceType = IntakeSourceType.pasted_text
    source_url: str | None = None
    source_reference: str | None = None
    portfolio_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None


class WorkItemCreate(BaseModel):
    title: str
    description: str | None = None
    type: WorkItemType = WorkItemType.requirement
    status: WorkItemStatus = WorkItemStatus.needs_triage
    priority: WorkItemPriority = WorkItemPriority.medium
    portfolio_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    acceptance_criteria: str | None = None
    risk: str | None = None
    tags: str | None = None
    due_date: date | None = None
    source_summary: str | None = None


class WorkItemUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    type: WorkItemType | None = None
    status: WorkItemStatus | None = None
    priority: WorkItemPriority | None = None
    portfolio_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    acceptance_criteria: str | None = None
    risk: str | None = None
    tags: str | None = None
    due_date: date | None = None
    source_summary: str | None = None


class WorkItemStatusUpdate(BaseModel):
    status: WorkItemStatus


class WorkItemResponse(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None = None
    type: WorkItemType
    status: WorkItemStatus
    priority: WorkItemPriority
    portfolio_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    reporter_id: uuid.UUID | None = None
    acceptance_criteria: str | None = None
    risk: str | None = None
    tags: str | None = None
    due_date: date | None = None
    source_summary: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class IntakeResponse(BaseModel):
    intake_id: uuid.UUID
    work_item: WorkItemResponse
    ai_suggestion: dict | str
    degraded: bool = False
```

- [ ] **Step 4: Add work item service**

Create `backend/app/work_items/service.py`:

```python
"""Work item service helpers."""

import json

from app.ai.service import AIService
from app.models.work_item import WorkItemStatus

ALLOWED_TRANSITIONS = {
    WorkItemStatus.needs_triage.value: {
        WorkItemStatus.needs_review.value,
        WorkItemStatus.ready_for_planning.value,
        WorkItemStatus.in_progress.value,
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.needs_review.value: {
        WorkItemStatus.needs_triage.value,
        WorkItemStatus.ready_for_planning.value,
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.ready_for_planning.value: {
        WorkItemStatus.in_progress.value,
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.in_progress.value: {
        WorkItemStatus.needs_validation.value,
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.needs_validation.value: {
        WorkItemStatus.in_progress.value,
        WorkItemStatus.done.value,
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.done.value: {
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.closed.value: set(),
}


def ensure_status_transition(current: str, next_status: str) -> None:
    if current == next_status:
        return
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if next_status not in allowed:
        raise ValueError(f"不允许从 {current} 流转到 {next_status}")


async def clarify_raw_intake(ai_service: AIService, raw_text: str) -> tuple[dict | str, bool]:
    try:
        suggestion = await ai_service.clarify_work_item(raw_text)
        return suggestion, False
    except Exception as exc:
        return {
            "title": raw_text.strip().splitlines()[0][:120] if raw_text.strip() else "未整理事项",
            "description": raw_text,
            "type": "task",
            "priority": "medium",
            "acceptance_criteria": "",
            "risk": f"AI 整理失败：{exc}",
        }, True


def suggestion_to_json_text(suggestion: dict | str) -> str:
    if isinstance(suggestion, str):
        return suggestion
    return json.dumps(suggestion, ensure_ascii=False)
```

- [ ] **Step 5: Add AI service method**

Modify `backend/app/ai/service.py` and add this method to `AIService` before `chat`:

```python
    async def clarify_work_item(self, raw_text: str) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是 RDTools 的研发事项整理助手。请把原始输入整理成一个结构化研发事项。"
                    "只返回 JSON，字段包括 title, description, type, priority, "
                    "acceptance_criteria, risk, split_suggestions, routing_suggestions。"
                    "type 只能是 requirement, bug, change, task, idea, decision_follow_up, technical_debt。"
                    "priority 只能是 critical, high, medium, low。"
                ),
            },
            {"role": "user", "content": raw_text},
        ]
        response = await self.provider.chat_completion(messages)
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            return {"raw_response": response}
```

- [ ] **Step 6: Create work item router**

Create `backend/app/work_items/router.py`:

```python
"""Unified work item router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.models.work_item import IntakeSource, WorkItem
from app.work_items.schemas import (
    IntakeCreate,
    IntakeResponse,
    WorkItemCreate,
    WorkItemResponse,
    WorkItemStatusUpdate,
    WorkItemUpdate,
)
from app.work_items.service import clarify_raw_intake, ensure_status_transition, suggestion_to_json_text

router = APIRouter(prefix="/work-items", tags=["统一事项池"])


@router.get("/", response_model=list[WorkItemResponse])
async def list_work_items(
    portfolio_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    status_filter: str | None = Query(None, alias="status"),
    type_filter: str | None = Query(None, alias="type"),
    owner_id: uuid.UUID | None = None,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(WorkItem)
    if portfolio_id:
        query = query.where(WorkItem.portfolio_id == portfolio_id)
    if team_id:
        query = query.where(WorkItem.team_id == team_id)
    if project_id:
        query = query.where(WorkItem.project_id == project_id)
    if status_filter:
        query = query.where(WorkItem.status == status_filter)
    if type_filter:
        query = query.where(WorkItem.type == type_filter)
    if owner_id:
        query = query.where(WorkItem.owner_id == owner_id)
    result = await db.execute(query.order_by(WorkItem.created_at.desc()).limit(limit))
    return result.scalars().all()


@router.post("/", response_model=WorkItemResponse, status_code=status.HTTP_201_CREATED)
async def create_work_item(
    data: WorkItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    work_item = WorkItem(**data.model_dump(), reporter_id=current_user.id)
    db.add(work_item)
    await db.flush()
    await db.refresh(work_item)
    return work_item


@router.post("/intake", response_model=IntakeResponse, status_code=status.HTTP_201_CREATED)
async def intake_work_item(
    data: IntakeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    suggestion, degraded = await clarify_raw_intake(ai_service, data.raw_text)
    title = suggestion.get("title") if isinstance(suggestion, dict) else None
    description = suggestion.get("description") if isinstance(suggestion, dict) else data.raw_text
    item_type = suggestion.get("type") if isinstance(suggestion, dict) else "task"
    priority = suggestion.get("priority") if isinstance(suggestion, dict) else "medium"
    acceptance_criteria = suggestion.get("acceptance_criteria") if isinstance(suggestion, dict) else None
    risk = suggestion.get("risk") if isinstance(suggestion, dict) else None
    work_item = WorkItem(
        title=title or data.raw_text.strip().splitlines()[0][:120] or "未整理事项",
        description=description or data.raw_text,
        type=item_type or "task",
        priority=priority or "medium",
        status="needs_triage",
        portfolio_id=data.portfolio_id,
        team_id=data.team_id,
        project_id=data.project_id,
        acceptance_criteria=acceptance_criteria,
        risk=risk,
        source_summary=data.source_reference,
        reporter_id=current_user.id,
    )
    db.add(work_item)
    await db.flush()
    intake = IntakeSource(
        work_item_id=work_item.id,
        source_type=data.source_type.value,
        raw_text=data.raw_text,
        source_url=data.source_url,
        source_reference=data.source_reference,
        created_by_id=current_user.id,
        ai_suggestion=suggestion_to_json_text(suggestion),
    )
    db.add(intake)
    await db.flush()
    await db.refresh(work_item)
    return IntakeResponse(intake_id=intake.id, work_item=work_item, ai_suggestion=suggestion, degraded=degraded)


@router.get("/{work_item_id}", response_model=WorkItemResponse)
async def get_work_item(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WorkItem).where(WorkItem.id == work_item_id))
    work_item = result.scalar_one_or_none()
    if not work_item:
        raise HTTPException(status_code=404, detail="事项不存在")
    return work_item


@router.put("/{work_item_id}", response_model=WorkItemResponse)
async def update_work_item(
    work_item_id: uuid.UUID,
    data: WorkItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WorkItem).where(WorkItem.id == work_item_id))
    work_item = result.scalar_one_or_none()
    if not work_item:
        raise HTTPException(status_code=404, detail="事项不存在")
    update_data = data.model_dump(exclude_unset=True)
    if "status" in update_data:
        ensure_status_transition(work_item.status, getattr(update_data["status"], "value", update_data["status"]))
    for field, value in update_data.items():
        setattr(work_item, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(work_item)
    return work_item


@router.patch("/{work_item_id}/status", response_model=WorkItemResponse)
async def update_work_item_status(
    work_item_id: uuid.UUID,
    data: WorkItemStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WorkItem).where(WorkItem.id == work_item_id))
    work_item = result.scalar_one_or_none()
    if not work_item:
        raise HTTPException(status_code=404, detail="事项不存在")
    try:
        ensure_status_transition(work_item.status, data.status.value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    work_item.status = data.status.value
    await db.flush()
    await db.refresh(work_item)
    return work_item
```

Create `backend/app/work_items/__init__.py`:

```python
"""Unified work item module."""
```

- [ ] **Step 7: Register router**

Modify `backend/app/main.py`:

```python
from app.work_items.router import router as work_items_router
```

Add:

```python
app.include_router(work_items_router, prefix=API_PREFIX)
```

- [ ] **Step 8: Run service tests and smoke tests**

Run:

```bash
cd backend
uv run pytest tests/test_work_items.py tests/test_api_smoke.py -q
```

Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add backend/app/work_items backend/app/ai/service.py backend/app/main.py backend/tests/test_work_items.py
git commit -m "feat: add unified work item api"
```

## Task 4: Add Frontend API Client and Navigation

**Files:**
- Modify: `frontend/src/api/client.js`
- Modify: `frontend/src/layouts/MainLayout.jsx`
- Modify: `frontend/src/App.jsx`
- Create: `frontend/src/pages/Workspace.jsx`
- Create: `frontend/src/pages/WorkItems.jsx`

- [ ] **Step 1: Add API clients**

Modify `frontend/src/api/client.js` and add:

```javascript
export const portfoliosApi = {
  list: () => api.get('/portfolios'),
  create: (data) => api.post('/portfolios', data),
  get: (id) => api.get(`/portfolios/${id}`),
  update: (id, data) => api.put(`/portfolios/${id}`, data),
};

export const workItemsApi = {
  list: (params = {}) => api.get('/work-items', { params }),
  intake: (data) => api.post('/work-items/intake', data),
  create: (data) => api.post('/work-items', data),
  get: (id) => api.get(`/work-items/${id}`),
  update: (id, data) => api.put(`/work-items/${id}`, data),
  updateStatus: (id, status) => api.patch(`/work-items/${id}/status`, { status }),
};
```

- [ ] **Step 2: Add Workspace page**

Create `frontend/src/pages/Workspace.jsx`:

```javascript
import { useEffect, useMemo, useState } from 'react';
import { AlertCircle, CheckCircle2, ClipboardList, Clock3, Plus, Send, ShieldAlert } from 'lucide-react';
import { workItemsApi } from '../api/client';

const statusLabels = {
  needs_triage: '待整理',
  needs_review: '待评审',
  ready_for_planning: '待排期',
  in_progress: '进行中',
  needs_validation: '待验证',
  done: '已完成',
  closed: '已关闭',
};

const priorityLabels = {
  critical: 'P0',
  high: 'P1',
  medium: 'P2',
  low: 'P3',
};

const demoItems = [
  { id: 'demo-1', title: '整理本周客户反馈', type: 'requirement', status: 'needs_triage', priority: 'high' },
  { id: 'demo-2', title: '发布前补充回归测试记录', type: 'task', status: 'needs_validation', priority: 'medium' },
  { id: 'demo-3', title: '登录失败错误提示不清晰', type: 'bug', status: 'in_progress', priority: 'high' },
];

export default function Workspace() {
  const [items, setItems] = useState(demoItems);

  useEffect(() => {
    const load = async () => {
      try {
        const res = await workItemsApi.list({ limit: 50 });
        setItems(res.data?.length ? res.data : []);
      } catch {
        setItems(demoItems);
      }
    };
    load();
  }, []);

  const stats = useMemo(() => ({
    needsTriage: items.filter((item) => item.status === 'needs_triage').length,
    inProgress: items.filter((item) => item.status === 'in_progress').length,
    needsValidation: items.filter((item) => item.status === 'needs_validation').length,
    highRisk: items.filter((item) => ['critical', 'high'].includes(item.priority)).length,
  }), [items]);

  const cards = [
    { label: '待整理事项', value: stats.needsTriage, icon: ClipboardList, color: 'text-indigo-600 bg-indigo-50' },
    { label: '进行中', value: stats.inProgress, icon: Clock3, color: 'text-blue-600 bg-blue-50' },
    { label: '待验证', value: stats.needsValidation, icon: CheckCircle2, color: 'text-emerald-600 bg-emerald-50' },
    { label: '高优先级', value: stats.highRisk, icon: ShieldAlert, color: 'text-red-600 bg-red-50' },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">工作台</h1>
          <p className="text-sm text-gray-500 mt-1">今天需要整理、推进、验证和发布的研发事项</p>
        </div>
        <a href="/work-items" className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700">
          <Plus className="h-4 w-4" />
          新增事项
        </a>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
        {cards.map((card) => (
          <div key={card.label} className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm text-gray-500">{card.label}</p>
                <p className="mt-2 text-2xl font-semibold text-gray-800">{card.value}</p>
              </div>
              <div className={`flex h-10 w-10 items-center justify-center rounded-lg ${card.color}`}>
                <card.icon className="h-5 w-5" />
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_360px]">
        <div className="rounded-lg border border-gray-100 bg-white shadow-sm">
          <div className="border-b border-gray-100 px-5 py-4">
            <h2 className="font-semibold text-gray-800">最新事项</h2>
          </div>
          <div className="divide-y divide-gray-100">
            {items.slice(0, 8).map((item) => (
              <div key={item.id} className="flex items-center justify-between gap-4 px-5 py-4">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-gray-800">{item.title}</p>
                  <p className="mt-1 text-xs text-gray-500">{item.type} · {statusLabels[item.status] || item.status}</p>
                </div>
                <span className="rounded bg-gray-100 px-2 py-1 text-xs font-medium text-gray-600">
                  {priorityLabels[item.priority] || item.priority}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-lg border border-amber-100 bg-amber-50 p-5">
          <div className="flex items-center gap-2 text-sm font-semibold text-amber-800">
            <AlertCircle className="h-4 w-4" />
            工作纪律
          </div>
          <p className="mt-3 text-sm leading-6 text-amber-800">
            所有需求、Bug、变更、想法、会议结论先进入事项池。没有进入事项池的工作默认不可排期、不可发布。
          </p>
          <a href="/work-items" className="mt-4 inline-flex items-center gap-2 text-sm font-medium text-amber-900">
            进入事项池
            <Send className="h-4 w-4" />
          </a>
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 3: Add Work Items page**

Create `frontend/src/pages/WorkItems.jsx` with intake form, list, board columns, and detail panel:

```javascript
import { useEffect, useMemo, useState } from 'react';
import { Bot, CheckCircle2, ClipboardList, Filter, Plus, Send, X } from 'lucide-react';
import { workItemsApi } from '../api/client';

const statuses = [
  ['needs_triage', '待整理'],
  ['needs_review', '待评审'],
  ['ready_for_planning', '待排期'],
  ['in_progress', '进行中'],
  ['needs_validation', '待验证'],
  ['done', '已完成'],
];

const typeLabels = {
  requirement: '需求',
  bug: 'Bug',
  change: '变更',
  task: '任务',
  idea: '想法',
  decision_follow_up: '决策跟进',
  technical_debt: '技术债',
};

const priorityLabels = {
  critical: 'P0',
  high: 'P1',
  medium: 'P2',
  low: 'P3',
};

const demoItems = [
  { id: 'demo-1', title: '客户要求导出发布报告', type: 'requirement', status: 'needs_triage', priority: 'high', description: '来自客户会议，需要整理验收标准。' },
  { id: 'demo-2', title: '测试执行结果无法回填', type: 'bug', status: 'in_progress', priority: 'critical', description: '发布前阻塞，需要优先处理。' },
];

export default function WorkItems() {
  const [items, setItems] = useState(demoItems);
  const [rawText, setRawText] = useState('');
  const [selected, setSelected] = useState(null);
  const [loading, setLoading] = useState(false);
  const [view, setView] = useState('board');

  const load = async () => {
    try {
      const res = await workItemsApi.list({ limit: 100 });
      setItems(res.data || []);
      setSelected((current) => current || res.data?.[0] || null);
    } catch {
      setItems(demoItems);
      setSelected((current) => current || demoItems[0]);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const grouped = useMemo(() => {
    return statuses.reduce((acc, [status]) => {
      acc[status] = items.filter((item) => item.status === status);
      return acc;
    }, {});
  }, [items]);

  const handleIntake = async (event) => {
    event.preventDefault();
    if (!rawText.trim()) return;
    setLoading(true);
    try {
      const res = await workItemsApi.intake({
        raw_text: rawText,
        source_type: 'pasted_text',
        source_reference: '手动粘贴',
      });
      const created = res.data.work_item;
      setItems((current) => [created, ...current]);
      setSelected(created);
      setRawText('');
    } catch {
      const created = {
        id: `local-${Date.now()}`,
        title: rawText.trim().split('\n')[0].slice(0, 120),
        description: rawText,
        type: 'task',
        status: 'needs_triage',
        priority: 'medium',
      };
      setItems((current) => [created, ...current]);
      setSelected(created);
      setRawText('');
    } finally {
      setLoading(false);
    }
  };

  const moveItem = async (item, status) => {
    try {
      const res = await workItemsApi.updateStatus(item.id, status);
      setItems((current) => current.map((candidate) => candidate.id === item.id ? res.data : candidate));
      setSelected(res.data);
    } catch {
      setItems((current) => current.map((candidate) => candidate.id === item.id ? { ...candidate, status } : candidate));
      setSelected((current) => current?.id === item.id ? { ...current, status } : current);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">事项池</h1>
          <p className="mt-1 text-sm text-gray-500">统一收集、整理、分流和推进研发工作</p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => setView('list')} className={`rounded-lg px-3 py-2 text-sm ${view === 'list' ? 'bg-gray-900 text-white' : 'bg-white text-gray-600 border border-gray-200'}`}>列表</button>
          <button onClick={() => setView('board')} className={`rounded-lg px-3 py-2 text-sm ${view === 'board' ? 'bg-gray-900 text-white' : 'bg-white text-gray-600 border border-gray-200'}`}>看板</button>
        </div>
      </div>

      <form onSubmit={handleIntake} className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm font-semibold text-gray-800">
          <Bot className="h-4 w-4 text-indigo-500" />
          多入口粘贴整理
        </div>
        <div className="mt-3 grid grid-cols-[1fr_auto] gap-3">
          <textarea
            value={rawText}
            onChange={(event) => setRawText(event.target.value)}
            rows={3}
            className="w-full rounded-lg border border-gray-200 px-3 py-2 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
            placeholder="粘贴需求、Bug、会议结论、客户反馈或临时任务..."
          />
          <button disabled={loading} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60">
            <Send className="h-4 w-4" />
            {loading ? '整理中' : '进入事项池'}
          </button>
        </div>
      </form>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[1fr_380px]">
        {view === 'board' ? (
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-3 2xl:grid-cols-6">
            {statuses.map(([status, label]) => (
              <div key={status} className="rounded-lg bg-gray-50 p-3">
                <div className="mb-3 flex items-center justify-between">
                  <span className="text-sm font-semibold text-gray-700">{label}</span>
                  <span className="rounded-full bg-white px-2 py-0.5 text-xs text-gray-500">{grouped[status]?.length || 0}</span>
                </div>
                <div className="space-y-2">
                  {(grouped[status] || []).map((item) => (
                    <button key={item.id} onClick={() => setSelected(item)} className="w-full rounded-lg border border-gray-100 bg-white p-3 text-left shadow-sm hover:border-indigo-200">
                      <div className="flex items-center justify-between">
                        <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600">{typeLabels[item.type] || item.type}</span>
                        <span className="text-xs font-medium text-gray-500">{priorityLabels[item.priority] || item.priority}</span>
                      </div>
                      <p className="mt-2 text-sm font-medium text-gray-800">{item.title}</p>
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="rounded-lg border border-gray-100 bg-white shadow-sm">
            <div className="flex items-center gap-2 border-b border-gray-100 px-4 py-3 text-sm font-semibold text-gray-700">
              <Filter className="h-4 w-4" />
              全部事项
            </div>
            <div className="divide-y divide-gray-100">
              {items.map((item) => (
                <button key={item.id} onClick={() => setSelected(item)} className="flex w-full items-center justify-between gap-4 px-4 py-3 text-left hover:bg-gray-50">
                  <div>
                    <p className="text-sm font-medium text-gray-800">{item.title}</p>
                    <p className="mt-1 text-xs text-gray-500">{typeLabels[item.type] || item.type} · {item.status}</p>
                  </div>
                  <span className="rounded bg-gray-100 px-2 py-1 text-xs text-gray-600">{priorityLabels[item.priority] || item.priority}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        <aside className="rounded-lg border border-gray-100 bg-white shadow-sm">
          {selected ? (
            <>
              <div className="flex items-center justify-between border-b border-gray-100 px-4 py-3">
                <div className="flex items-center gap-2 text-sm font-semibold text-gray-800">
                  <ClipboardList className="h-4 w-4 text-indigo-500" />
                  事项详情
                </div>
                <button onClick={() => setSelected(null)} className="rounded p-1 hover:bg-gray-100">
                  <X className="h-4 w-4 text-gray-400" />
                </button>
              </div>
              <div className="space-y-4 p-4">
                <div>
                  <h2 className="font-semibold text-gray-800">{selected.title}</h2>
                  <p className="mt-2 text-sm leading-6 text-gray-500">{selected.description || '暂无描述'}</p>
                </div>
                <div className="grid grid-cols-2 gap-3 text-sm">
                  <div className="rounded-lg bg-gray-50 p-3">
                    <div className="text-gray-400">类型</div>
                    <div className="mt-1 font-medium text-gray-700">{typeLabels[selected.type] || selected.type}</div>
                  </div>
                  <div className="rounded-lg bg-gray-50 p-3">
                    <div className="text-gray-400">优先级</div>
                    <div className="mt-1 font-medium text-gray-700">{priorityLabels[selected.priority] || selected.priority}</div>
                  </div>
                </div>
                <div>
                  <div className="mb-2 text-sm font-medium text-gray-700">推进状态</div>
                  <div className="grid grid-cols-2 gap-2">
                    {statuses.map(([status, label]) => (
                      <button key={status} onClick={() => moveItem(selected, status)} className={`rounded-lg border px-3 py-2 text-sm ${selected.status === status ? 'border-indigo-500 bg-indigo-50 text-indigo-700' : 'border-gray-200 text-gray-600 hover:bg-gray-50'}`}>
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="rounded-lg border border-emerald-100 bg-emerald-50 p-3">
                  <div className="flex items-center gap-2 text-sm font-medium text-emerald-800">
                    <CheckCircle2 className="h-4 w-4" />
                    验收标准
                  </div>
                  <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-emerald-800">{selected.acceptance_criteria || '待 AI 或负责人补充'}</p>
                </div>
              </div>
            </>
          ) : (
            <div className="p-8 text-center text-sm text-gray-500">选择一个事项查看详情</div>
          )}
        </aside>
      </div>
    </div>
  );
}
```

- [ ] **Step 4: Add routes**

Modify `frontend/src/App.jsx`:

```javascript
const Workspace = lazy(() => import('./pages/Workspace'));
const WorkItems = lazy(() => import('./pages/WorkItems'));
```

Use `Workspace` for the index route:

```javascript
<Route index element={<Workspace />} />
<Route path="dashboard" element={<Dashboard />} />
<Route path="work-items" element={<WorkItems />} />
```

- [ ] **Step 5: Group navigation**

Modify `frontend/src/layouts/MainLayout.jsx` so top-level navigation includes:

```javascript
const navigation = [
  { name: '工作台', href: '/', icon: LayoutDashboard },
  { name: '事项池', href: '/work-items', icon: FileText },
  { name: '计划', href: '/sprints', icon: Zap },
  { name: '验证', href: '/test-runs', icon: CheckCircle2 },
  { name: '发布', href: '/releases', icon: Rocket },
  { name: '知识', href: '/wiki', icon: BookOpen },
  { name: '组织', href: '/team', icon: Users },
  { name: '洞察', href: '/insights', icon: BarChart3 },
  { name: 'AI助手', href: '/ai', icon: Bot },
];
```

Add page titles:

```javascript
  '/dashboard': '仪表盘',
  '/work-items': '事项池',
```

- [ ] **Step 6: Run frontend checks**

Run:

```bash
cd frontend
npm run build
```

Expected: build succeeds.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/api/client.js frontend/src/layouts/MainLayout.jsx frontend/src/App.jsx frontend/src/pages/Workspace.jsx frontend/src/pages/WorkItems.jsx
git commit -m "feat: add work item workspace ui"
```

## Task 5: Acceptance Verification

**Files:**
- Modify: `backend/tests/test_api_smoke.py`
- Test only after all previous tasks are complete.

- [ ] **Step 1: Update OpenAPI tag smoke test**

Modify `backend/tests/test_api_smoke.py` and add these expected tags:

```python
        "产品线/客户",
        "统一事项池",
```

- [ ] **Step 2: Run backend test suite**

Run:

```bash
cd backend
uv run pytest -q
```

Expected: PASS.

- [ ] **Step 3: Run frontend build**

Run:

```bash
cd frontend
npm run build
```

Expected: PASS.

- [ ] **Step 4: Manual acceptance checklist**

Verify in the browser after starting the app:

```bash
cd backend
uv run uvicorn app.main:app --reload
```

```bash
cd frontend
npm run dev
```

Checklist:

- Login still routes into the protected app.
- `/` shows Workspace instead of the old dashboard.
- `/dashboard` still shows the old dashboard.
- `/work-items` loads without console errors.
- Pasting raw text creates a new item in `needs_triage`.
- Moving an item from `needs_triage` to `needs_review` works.
- Moving an item from `done` to `in_progress` is rejected by the backend.
- Existing pages remain reachable by direct route.

- [ ] **Step 5: Commit verification updates**

```bash
git add backend/tests/test_api_smoke.py
git commit -m "test: cover productized work item api"
```

## Self-Review

Spec coverage:

- Product line/customer highest boundary: covered by `Portfolio`.
- Team execution organization: covered by `Team`, `TeamMember`, and `ProjectTeam`.
- Project delivery unit: covered by `Project.portfolio_id` and team links.
- Unified work item pool: covered by `WorkItem`, `IntakeSource`, API, and Work Items UI.
- Multi-source intake: covered by `IntakeSourceType` and `/work-items/intake`.
- AI clarification with degraded behavior: covered by `clarify_raw_intake`.
- Workflow states: covered by `WorkItemStatus` and transition validation.
- Workspace and workflow navigation: covered by `Workspace`, `WorkItems`, and `MainLayout`.
- Test and release deep linkage: intentionally deferred because it depends on the new `WorkItem` identity being stable first.

Placeholder scan:

- No unresolved placeholder markers are used.
- Deferred items are explicitly listed as follow-up plans, not hidden inside implementation steps.

Type consistency:

- `Portfolio`, `Team`, `ProjectTeam`, `WorkItem`, and `IntakeSource` names are consistent across models, schemas, routers, tests, and frontend API client.
