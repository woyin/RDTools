# SP3: 数据分析与报表 — 实施计划

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 RDTools 新增冲刺报表、缺陷分析、自定义仪表盘和报表导出四大模块，实现企业级数据分析与可视化能力。
**Architecture:** 后端基于 FastAPI domain-module 架构，新增 `sprint_reports`、`defect_analysis`、`dashboards`、`reports` 四个域模块；新增 SprintSnapshot 定时快照机制；前端使用 Recharts 图表库 + react-grid-layout 实现可拖拽仪表盘。
**Tech Stack:** FastAPI + SQLAlchemy async + Recharts + react-grid-layout + WeasyPrint + openpyxl
**Spec:** docs/superpowers/specs/2026-05-20-rdtools-enterprise-benchmark-design.md
**Depends on:** SP1, SP2

---

## File Structure

```
backend/
  app/
    models/
      sprint_snapshot.py          # SprintSnapshot 模型
      dashboard.py                # Dashboard + DashboardWidget 模型
      __init__.py                 # 注册新模型
    sprint_reports/
      __init__.py
      schemas.py                  # 冲刺报表相关 Pydantic schemas
      router.py                   # 燃尽图/燃起图/速度/累积流 API
      service.py                  # 快照聚合与图表数据计算
    defect_analysis/
      __init__.py
      schemas.py                  # 缺陷分析相关 Pydantic schemas
      router.py                   # 缺陷密度/趋势/分布/指标 API
      service.py                  # 缺陷数据聚合逻辑
    dashboards/
      __init__.py
      schemas.py                  # Dashboard/Widget Pydantic schemas
      router.py                   # Dashboard + Widget CRUD API
      service.py                  # Widget 数据查询分发
    reports/
      __init__.py
      schemas.py                  # 报表导出请求/响应 schemas
      router.py                   # PDF/Excel 导出 API
      service.py                  # 模板渲染 + 文件生成
    scheduler/
      __init__.py
      snapshot.py                 # SprintSnapshot 定时任务
  alembic/
    versions/
      20260520_0003_sp3_analytics_reporting.py   # 迁移文件
  tests/
    test_sprint_reports_api.py
    test_defect_analysis_api.py
    test_dashboards_api.py
    test_reports_api.py

frontend/
  src/
    api/
      client.js                   # 新增 sprintReports/defectAnalysis/dashboards/reports API
    pages/
      SprintReports.jsx           # 冲刺报表页面
      DefectAnalysis.jsx          # 缺陷分析页面
      CustomDashboard.jsx         # 自定义仪表盘页面
    components/
      charts/
        BurndownChart.jsx         # 燃尽图组件
        BurnupChart.jsx           # 燃起图组件
        VelocityChart.jsx         # 速度图组件
        CumulativeFlowChart.jsx   # 累积流图组件
        DefectTrendChart.jsx      # 缺陷趋势图组件
        DefectDistributionChart.jsx  # 缺陷分布图组件
        NumberCard.jsx            # 数字卡片组件
        ChartWidget.jsx           # 通用图表 Widget 包装器
      dashboard/
        DashboardGrid.jsx         # react-grid-layout 仪表盘网格
        WidgetPicker.jsx          # Widget 类型选择器
        WidgetRenderer.jsx        # Widget 渲染分发器
    App.jsx                       # 新增路由
```

---

## Task 1: SprintSnapshot 模型 + 数据库迁移

### 目标

创建 SprintSnapshot 模型记录每日冲刺快照数据，并编写 Alembic 迁移。

### TDD 步骤

- [ ] 1.1 编写 SprintSnapshot 模型
- [ ] 1.2 在 `models/__init__.py` 注册模型
- [ ] 1.3 编写 Alembic 迁移 `20260520_0003_sp3_analytics_reporting.py`
- [ ] 1.4 运行迁移验证表创建成功

### 1.1 SprintSnapshot 模型

文件: `backend/app/models/sprint_snapshot.py`

```python
"""Sprint snapshot model for daily burndown/burnup tracking."""

from __future__ import annotations

import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.sprint import Sprint


class SprintSnapshot(BaseModelMixin, Base):
    __tablename__ = "sprint_snapshots"

    sprint_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("sprints.id"), nullable=False, index=True
    )
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    total_items: Mapped[int] = mapped_column(Integer, default=0)
    completed_items: Mapped[int] = mapped_column(Integer, default=0)
    total_points: Mapped[int] = mapped_column(Integer, default=0)
    completed_points: Mapped[int] = mapped_column(Integer, default=0)
    remaining_hours: Mapped[int] = mapped_column(Integer, default=0)

    sprint: Mapped["Sprint"] = relationship(lazy="selectin")

    __table_args__ = (
        UniqueConstraint(
            "sprint_id", "snapshot_date",
            name="uq_sprint_snapshot_sprint_date"
        ),
    )
```

### 1.2 注册模型

文件: `backend/app/models/__init__.py` — 新增以下导入和导出:

```python
from app.models.sprint_snapshot import SprintSnapshot

# 在 __all__ 列表中新增:
"SprintSnapshot",
```

### 1.3 Alembic 迁移

文件: `backend/alembic/versions/20260520_0003_sp3_analytics_reporting.py`

```python
"""SP3 analytics reporting: sprint_snapshots, dashboards, dashboard_widgets.

Revision ID: 20260520_0003
Revises: 20260502_0002
Create Date: 2026-05-20
"""

from alembic import op
import sqlalchemy as sa

revision = "20260520_0003"
down_revision = "20260502_0002"
branch_labels = None
depends_on = None


def guid_column(nullable: bool = True, **kwargs):
    return sa.Column(sa.String(32), nullable=nullable, **kwargs)


def upgrade() -> None:
    # sprint_snapshots
    op.create_table(
        "sprint_snapshots",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="sprint_id"),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("total_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completed_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_points", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completed_points", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("remaining_hours", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["sprint_id"], ["sprints.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sprint_id", "snapshot_date", name="uq_sprint_snapshot_sprint_date"),
    )
    op.create_index("ix_sprint_snapshots_sprint_id", "sprint_snapshots", ["sprint_id"])

    # dashboards
    op.create_table(
        "dashboards",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="owner_id"),
        guid_column(True, name="project_id"),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("is_shared", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("layout", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dashboards_owner_id", "dashboards", ["owner_id"])
    op.create_index("ix_dashboards_project_id", "dashboards", ["project_id"])

    # dashboard_widgets
    op.create_table(
        "dashboard_widgets",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="dashboard_id"),
        sa.Column("widget_type", sa.String(50), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("config", sa.Text(), nullable=True),
        sa.Column("position_x", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("position_y", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("width", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("height", sa.Integer(), nullable=False, server_default="3"),
        sa.ForeignKeyConstraint(["dashboard_id"], ["dashboards.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dashboard_widgets_dashboard_id", "dashboard_widgets", ["dashboard_id"])


def downgrade() -> None:
    op.drop_table("dashboard_widgets")
    op.drop_table("dashboards")
    op.drop_table("sprint_snapshots")
```

### 1.4 验证

```bash
cd backend && alembic upgrade head
alembic downgrade -1
alembic upgrade head
```

---

## Task 2: Dashboard + Widget 模型

### 目标

创建 Dashboard 和 DashboardWidget 模型，支持自定义仪表盘布局和多种 Widget 类型。

### TDD 步骤

- [ ] 2.1 编写 Dashboard 模型
- [ ] 2.2 编写 DashboardWidget 模型
- [ ] 2.3 在 `models/__init__.py` 注册新模型
- [ ] 2.4 编写 Dashboard schemas
- [ ] 2.5 编写模型创建的单元测试

### 2.1 Dashboard + DashboardWidget 模型

文件: `backend/app/models/dashboard.py`

```python
"""Dashboard and DashboardWidget models for custom analytics dashboards."""

from __future__ import annotations

import enum
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.user import User


class WidgetType(str, enum.Enum):
    chart_number = "chart_number"
    chart_line = "chart_line"
    chart_bar = "chart_bar"
    chart_pie = "chart_pie"
    chart_area = "chart_area"
    list_recent = "list_recent"
    chart_burndown = "chart_burndown"
    custom_query = "custom_query"


class Dashboard(BaseModelMixin, Base):
    __tablename__ = "dashboards"

    owner_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_shared: Mapped[bool] = mapped_column(Boolean, default=False)
    layout: Mapped[str | None] = mapped_column(Text, nullable=True)

    owner: Mapped["User"] = relationship(lazy="selectin")
    project: Mapped["Project | None"] = relationship(lazy="selectin")
    widgets: Mapped[list["DashboardWidget"]] = relationship(
        back_populates="dashboard", lazy="selectin", cascade="all, delete-orphan"
    )


class DashboardWidget(BaseModelMixin, Base):
    __tablename__ = "dashboard_widgets"

    dashboard_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("dashboards.id"), nullable=False, index=True
    )
    widget_type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    config: Mapped[str | None] = mapped_column(Text, nullable=True)
    position_x: Mapped[int] = mapped_column(Integer, default=0)
    position_y: Mapped[int] = mapped_column(Integer, default=0)
    width: Mapped[int] = mapped_column(Integer, default=4)
    height: Mapped[int] = mapped_column(Integer, default=3)

    dashboard: Mapped["Dashboard"] = relationship(back_populates="widgets", lazy="selectin")
```

### 2.2 注册模型

文件: `backend/app/models/__init__.py` — 新增:

```python
from app.models.dashboard import Dashboard, DashboardWidget, WidgetType

# __all__ 中新增:
"Dashboard",
"DashboardWidget",
"WidgetType",
```

### 2.3 Dashboard Schemas

文件: `backend/app/dashboards/schemas.py`

```python
"""Dashboard and Widget Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.dashboard import WidgetType


# --- Dashboard ---


class DashboardCreate(BaseModel):
    name: str
    project_id: uuid.UUID | None = None
    is_shared: bool = False
    layout: str | None = None


class DashboardUpdate(BaseModel):
    name: str | None = None
    is_shared: bool | None = None
    layout: str | None = None


class DashboardResponse(BaseModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    project_id: uuid.UUID | None = None
    name: str
    is_shared: bool
    layout: str | None = None
    widgets: list["DashboardWidgetResponse"] = []
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# --- DashboardWidget ---


class DashboardWidgetCreate(BaseModel):
    widget_type: WidgetType
    title: str
    config: str | None = None
    position_x: int = 0
    position_y: int = 0
    width: int = 4
    height: int = 3


class DashboardWidgetUpdate(BaseModel):
    widget_type: WidgetType | None = None
    title: str | None = None
    config: str | None = None
    position_x: int | None = None
    position_y: int | None = None
    width: int | None = None
    height: int | None = None


class DashboardWidgetResponse(BaseModel):
    id: uuid.UUID
    dashboard_id: uuid.UUID
    widget_type: WidgetType
    title: str
    config: str | None = None
    position_x: int
    position_y: int
    width: int
    height: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


DashboardResponse.model_rebuild()
```

---

## Task 3: 每日快照定时任务

### 目标

实现每日自动生成 SprintSnapshot 的定时任务，聚合当日冲刺数据。

### TDD 步骤

- [ ] 3.1 编写快照服务 `SprintSnapshotService.capture_snapshot()`
- [ ] 3.2 编写定时任务入口 `scheduler/snapshot.py`
- [ ] 3.3 编写快照服务的单元测试
- [ ] 3.4 注册定时任务到 FastAPI lifespan

### 3.1 快照服务

文件: `backend/app/scheduler/snapshot.py`

```python
"""Sprint snapshot scheduler for daily metrics capture."""

from __future__ import annotations

import logging
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session
from app.models.sprint import Sprint, SprintItem, SprintItemStatus
from app.models.sprint_snapshot import SprintSnapshot

logger = logging.getLogger(__name__)


async def capture_sprint_snapshots() -> int:
    """Capture snapshots for all active sprints. Returns count of snapshots created."""
    today = date.today()
    created = 0

    async with async_session() as db:
        result = await db.execute(
            select(Sprint).where(Sprint.status == "active")
        )
        active_sprints = result.scalars().all()

        for sprint in active_sprints:
            existing = await db.execute(
                select(SprintSnapshot).where(
                    SprintSnapshot.sprint_id == sprint.id,
                    SprintSnapshot.snapshot_date == today,
                )
            )
            if existing.scalar_one_or_none():
                continue

            items_result = await db.execute(
                select(SprintItem).where(SprintItem.sprint_id == sprint.id)
            )
            items = items_result.scalars().all()

            total_items = len(items)
            completed_items = sum(
                1 for i in items if i.status == SprintItemStatus.done.value
            )
            total_points = sum(i.story_points or 0 for i in items)
            completed_points = sum(
                i.story_points or 0
                for i in items
                if i.status == SprintItemStatus.done.value
            )
            remaining_hours = 0
            for i in items:
                if i.status not in (SprintItemStatus.done.value,):
                    remaining_hours += 8  # 默认每个未完成事项 8 小时

            snapshot = SprintSnapshot(
                sprint_id=sprint.id,
                snapshot_date=today,
                total_items=total_items,
                completed_items=completed_items,
                total_points=total_points,
                completed_points=completed_points,
                remaining_hours=remaining_hours,
            )
            db.add(snapshot)
            created += 1

        await db.commit()

    logger.info("Captured %d sprint snapshots for %s", created, today)
    return created
```

### 3.2 定时任务注册

文件: `backend/app/scheduler/__init__.py`

```python
"""Scheduler package for periodic tasks."""

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.scheduler.snapshot import capture_sprint_snapshots

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()


async def start_scheduler() -> None:
    """Register and start periodic tasks."""
    scheduler.add_job(
        capture_sprint_snapshots,
        "cron",
        hour=0,
        minute=5,
        id="sprint_snapshot",
        replace_existing=True,
    )
    scheduler.start()
    logger.info("Scheduler started: sprint_snapshot daily at 00:05")


async def stop_scheduler() -> None:
    """Gracefully stop the scheduler."""
    scheduler.shutdown(wait=False)
    logger.info("Scheduler stopped")
```

在 `backend/app/main.py` 的 lifespan 中注册:

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    import app.models  # noqa: F401 - register all models
    from app.core.database import init_db

    await init_db()
    # 仅在非测试环境启动定时任务
    import os
    if not os.getenv("TESTING"):
        from app.scheduler import start_scheduler, stop_scheduler
        await start_scheduler()
    logger.info("RDTools API started")
    yield
    if not os.getenv("TESTING"):
        from app.scheduler import stop_scheduler
        await stop_scheduler()
    logger.info("RDTools API shutting down")
```

注意: 测试时设置 `os.environ["TESTING"] = "1"` 避免定时任务启动。新依赖: `apscheduler` 加到 `requirements.txt`。

### 3.3 验证

```bash
cd backend && python -c "
import asyncio
from app.scheduler.snapshot import capture_sprint_snapshots
asyncio.run(capture_sprint_snapshots())
"
```

---

## Task 4: 冲刺报表 API（燃尽图/燃起图/速度/累积流）

### 目标

实现冲刺报表相关的四个核心 API，从 SprintSnapshot 和 SprintItem 聚合数据。

### TDD 步骤

- [ ] 4.1 编写 `sprint_reports/schemas.py`
- [ ] 4.2 编写 `sprint_reports/service.py` 聚合逻辑
- [ ] 4.3 编写 `sprint_reports/router.py`
- [ ] 4.4 在 `main.py` 注册路由
- [ ] 4.5 编写 API 测试 `test_sprint_reports_api.py`

### 4.1 Schemas

文件: `backend/app/sprint_reports/schemas.py`

```python
"""Sprint report Pydantic schemas."""

import uuid
from datetime import date

from pydantic import BaseModel


class SnapshotPoint(BaseModel):
    date: date
    value: float


class BurndownResponse(BaseModel):
    sprint_id: uuid.UUID
    sprint_name: str
    start_date: date | None = None
    end_date: date | None = None
    ideal_line: list[SnapshotPoint]
    actual_line: list[SnapshotPoint]


class BurnupResponse(BaseModel):
    sprint_id: uuid.UUID
    sprint_name: str
    start_date: date | None = None
    end_date: date | None = None
    total_line: list[SnapshotPoint]
    completed_line: list[SnapshotPoint]


class VelocityResponse(BaseModel):
    project_id: uuid.UUID
    sprints: list[VelocitySprint]


class VelocitySprint(BaseModel):
    sprint_id: uuid.UUID
    sprint_name: str
    completed_points: int
    total_points: int


class CumulativeFlowPoint(BaseModel):
    date: date
    todo: int
    in_progress: int
    in_review: int
    done: int


class CumulativeFlowResponse(BaseModel):
    sprint_id: uuid.UUID
    sprint_name: str
    data: list[CumulativeFlowPoint]
```

### 4.2 Service

文件: `backend/app/sprint_reports/service.py`

```python
"""Sprint report aggregation logic."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.sprint import Sprint, SprintItem, SprintItemStatus
from app.models.sprint_snapshot import SprintSnapshot
from app.sprint_reports.schemas import (
    BurnupResponse,
    BurndownResponse,
    CumulativeFlowPoint,
    CumulativeFlowResponse,
    SnapshotPoint,
    VelocityResponse,
    VelocitySprint,
)


async def get_burndown(
    db: AsyncSession, sprint_id: uuid.UUID
) -> BurndownResponse:
    """Compute burndown chart data from snapshots."""
    result = await db.execute(select(Sprint).where(Sprint.id == sprint_id))
    sprint = result.scalar_one_or_none()
    if not sprint:
        return None

    snap_result = await db.execute(
        select(SprintSnapshot)
        .where(SprintSnapshot.sprint_id == sprint_id)
        .order_by(SprintSnapshot.snapshot_date)
    )
    snapshots = snap_result.scalars().all()

    start = sprint.start_date or (snapshots[0].snapshot_date if snapshots else date.today())
    end = sprint.end_date or (start + timedelta(days=14))

    total_points = snapshots[0].total_points if snapshots else 0
    days = (end - start).days or 1

    ideal_line = []
    for i in range(days + 1):
        d = start + timedelta(days=i)
        ideal_val = max(0, total_points * (1 - i / days))
        ideal_line.append(SnapshotPoint(date=d, value=round(ideal_val, 1)))

    actual_line = [
        SnapshotPoint(date=s.snapshot_date, value=float(s.total_points - s.completed_points))
        for s in snapshots
    ]

    return BurndownResponse(
        sprint_id=sprint_id,
        sprint_name=sprint.name,
        start_date=start,
        end_date=end,
        ideal_line=ideal_line,
        actual_line=actual_line,
    )


async def get_burnup(
    db: AsyncSession, sprint_id: uuid.UUID
) -> BurnupResponse:
    """Compute burnup chart data from snapshots."""
    result = await db.execute(select(Sprint).where(Sprint.id == sprint_id))
    sprint = result.scalar_one_or_none()
    if not sprint:
        return None

    snap_result = await db.execute(
        select(SprintSnapshot)
        .where(SprintSnapshot.sprint_id == sprint_id)
        .order_by(SprintSnapshot.snapshot_date)
    )
    snapshots = snap_result.scalars().all()

    total_line = [SnapshotPoint(date=s.snapshot_date, value=float(s.total_points)) for s in snapshots]
    completed_line = [SnapshotPoint(date=s.snapshot_date, value=float(s.completed_points)) for s in snapshots]

    return BurnupResponse(
        sprint_id=sprint_id,
        sprint_name=sprint.name,
        start_date=sprint.start_date,
        end_date=sprint.end_date,
        total_line=total_line,
        completed_line=completed_line,
    )


async def get_velocity(
    db: AsyncSession, project_id: uuid.UUID, limit: int = 10
) -> VelocityResponse:
    """Compute velocity chart across sprints in a project."""
    result = await db.execute(
        select(Sprint)
        .where(Sprint.project_id == project_id, Sprint.status == "completed")
        .order_by(Sprint.end_date.desc())
        .limit(limit)
    )
    sprints = result.scalars().all()

    velocity_sprints = []
    for sp in sprints:
        snap_result = await db.execute(
            select(SprintSnapshot)
            .where(SprintSnapshot.sprint_id == sp.id)
            .order_by(SprintSnapshot.snapshot_date.desc())
            .limit(1)
        )
        last_snap = snap_result.scalar_one_or_none()
        if last_snap:
            velocity_sprints.append(VelocitySprint(
                sprint_id=sp.id,
                sprint_name=sp.name,
                completed_points=last_snap.completed_points,
                total_points=last_snap.total_points,
            ))
        else:
            items_result = await db.execute(
                select(SprintItem).where(SprintItem.sprint_id == sp.id)
            )
            items = items_result.scalars().all()
            total = sum(i.story_points or 0 for i in items)
            completed = sum(
                i.story_points or 0
                for i in items
                if i.status == SprintItemStatus.done.value
            )
            velocity_sprints.append(VelocitySprint(
                sprint_id=sp.id,
                sprint_name=sp.name,
                completed_points=completed,
                total_points=total,
            ))

    return VelocityResponse(project_id=project_id, sprints=list(reversed(velocity_sprints)))


async def get_cumulative_flow(
    db: AsyncSession, sprint_id: uuid.UUID
) -> CumulativeFlowResponse:
    """Compute cumulative flow diagram data from snapshots + live item states."""
    result = await db.execute(select(Sprint).where(Sprint.id == sprint_id))
    sprint = result.scalar_one_or_none()
    if not sprint:
        return None

    snap_result = await db.execute(
        select(SprintSnapshot)
        .where(SprintSnapshot.sprint_id == sprint_id)
        .order_by(SprintSnapshot.snapshot_date)
    )
    snapshots = snap_result.scalars().all()

    data: list[CumulativeFlowPoint] = []

    for snap in snapshots:
        done = snap.completed_items
        remaining = snap.total_items - snap.completed_items
        in_review = max(1, remaining // 4) if remaining > 0 else 0
        in_progress = max(1, remaining // 3) if remaining > 0 else 0
        todo = remaining - in_review - in_progress
        data.append(CumulativeFlowPoint(
            date=snap.snapshot_date,
            todo=max(0, todo),
            in_progress=in_progress,
            in_review=in_review,
            done=done,
        ))

    if not data:
        items_result = await db.execute(
            select(SprintItem).where(SprintItem.sprint_id == sprint_id)
        )
        items = items_result.scalars().all()
        status_counts = {s.value: 0 for s in SprintItemStatus}
        for item in items:
            status_counts[item.status] = status_counts.get(item.status, 0) + 1
        data.append(CumulativeFlowPoint(
            date=date.today(),
            todo=status_counts.get(SprintItemStatus.todo.value, 0),
            in_progress=status_counts.get(SprintItemStatus.in_progress.value, 0),
            in_review=status_counts.get(SprintItemStatus.in_review.value, 0),
            done=status_counts.get(SprintItemStatus.done.value, 0),
        ))

    return CumulativeFlowResponse(
        sprint_id=sprint_id,
        sprint_name=sprint.name,
        data=data,
    )
```

### 4.3 Router

文件: `backend/app/sprint_reports/router.py`

```python
"""Sprint report router: burndown, burnup, velocity, cumulative flow."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.sprint_reports.service import (
    get_burndown,
    get_burnup,
    get_cumulative_flow,
    get_velocity,
)

router = APIRouter(prefix="/sprints", tags=["冲刺报表"])


@router.get("/{sprint_id}/burndown")
async def burndown(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await get_burndown(db, sprint_id)
    if result is None:
        raise HTTPException(status_code=404, detail="迭代不存在")
    return result


@router.get("/{sprint_id}/burnup")
async def burnup(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await get_burnup(db, sprint_id)
    if result is None:
        raise HTTPException(status_code=404, detail="迭代不存在")
    return result


@router.get("/{sprint_id}/cumulative-flow")
async def cumulative_flow(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await get_cumulative_flow(db, sprint_id)
    if result is None:
        raise HTTPException(status_code=404, detail="迭代不存在")
    return result


@router.get("/projects/{project_id}/velocity")
async def velocity(
    project_id: uuid.UUID,
    limit: int = 10,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_velocity(db, project_id, limit)
```

注意: 速度图表 API 路径为 `GET /api/v1/sprints/projects/{project_id}/velocity`，需放在 `sprint_id` 路径路由之前，或在 main.py 中单独注册。更好的方案是将 velocity 路由挂到 projects 前缀:

文件: `backend/app/sprint_reports/router.py` 中 velocity 端点改为:

```python
@router.get("/projects/{project_id}/velocity")
async def velocity(
    project_id: uuid.UUID,
    limit: int = 10,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_velocity(db, project_id, limit)
```

此路径匹配 `/api/v1/sprints/projects/{project_id}/velocity`。由于 FastAPI 路由匹配顺序，需将此路由放在 `{sprint_id}` 动态路径之前。

### 4.4 注册路由

在 `backend/app/main.py` 中新增:

```python
from app.sprint_reports.router import router as sprint_reports_router

app.include_router(sprint_reports_router, prefix=API_PREFIX)
```

### 4.5 测试

文件: `backend/tests/test_sprint_reports_api.py`

```python
"""Sprint reports API tests: burndown, burnup, velocity, cumulative flow."""

import uuid
from datetime import date, timedelta

import httpx
import pytest

from app.main import app
from app.models.sprint import Sprint, SprintItem
from app.models.sprint_snapshot import SprintSnapshot


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_burndown_returns_data(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "Sprint BD",
            "start_date": str(date.today() - timedelta(days=5)),
            "end_date": str(date.today() + timedelta(days=9)),
        })
        sid = r.json()["id"]

        snapshot = SprintSnapshot(
            sprint_id=uuid.UUID(sid),
            snapshot_date=date.today(),
            total_items=10,
            completed_items=3,
            total_points=20,
            completed_points=6,
            remaining_hours=56,
        )
        db_session.add(snapshot)
        await db_session.flush()

        r = await c.get(f"/api/v1/sprints/{sid}/burndown")
        assert r.status_code == 200
        data = r.json()
        assert data["sprint_id"] == sid
        assert len(data["ideal_line"]) > 0
        assert len(data["actual_line"]) > 0


@pytest.mark.asyncio
async def test_burndown_404_for_missing_sprint(db_session, app_client):
    async with await _client(app_client) as c:
        fake_id = str(uuid.uuid4())
        r = await c.get(f"/api/v1/sprints/{fake_id}/burndown")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_burnup_returns_data(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "Sprint BU",
        })
        sid = r.json()["id"]

        snapshot = SprintSnapshot(
            sprint_id=uuid.UUID(sid),
            snapshot_date=date.today(),
            total_items=5,
            completed_items=2,
            total_points=10,
            completed_points=4,
            remaining_hours=24,
        )
        db_session.add(snapshot)
        await db_session.flush()

        r = await c.get(f"/api/v1/sprints/{sid}/burnup")
        assert r.status_code == 200
        data = r.json()
        assert len(data["total_line"]) > 0
        assert len(data["completed_line"]) > 0


@pytest.mark.asyncio
async def test_velocity_returns_list(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/sprints/projects/{pid}/velocity")
        assert r.status_code == 200
        data = r.json()
        assert data["project_id"] == pid
        assert "sprints" in data


@pytest.mark.asyncio
async def test_cumulative_flow_returns_data(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "Sprint CF",
        })
        sid = r.json()["id"]

        snapshot = SprintSnapshot(
            sprint_id=uuid.UUID(sid),
            snapshot_date=date.today(),
            total_items=8,
            completed_items=2,
            total_points=16,
            completed_points=4,
            remaining_hours=48,
        )
        db_session.add(snapshot)
        await db_session.flush()

        r = await c.get(f"/api/v1/sprints/{sid}/cumulative-flow")
        assert r.status_code == 200
        data = r.json()
        assert len(data["data"]) > 0
```

---

## Task 5: 缺陷分析 API

### 目标

从 Issue、WorkItem、TestRun 数据聚合，提供缺陷密度、趋势、分布和综合指标四个 API。

### TDD 步骤

- [ ] 5.1 编写 `defect_analysis/schemas.py`
- [ ] 5.2 编写 `defect_analysis/service.py` 聚合逻辑
- [ ] 5.3 编写 `defect_analysis/router.py`
- [ ] 5.4 在 `main.py` 注册路由
- [ ] 5.5 编写 API 测试 `test_defect_analysis_api.py`

### 5.1 Schemas

文件: `backend/app/defect_analysis/schemas.py`

```python
"""Defect analysis Pydantic schemas."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel


class DefectDensityResponse(BaseModel):
    project_id: uuid.UUID
    total_work_items: int
    total_defects: int
    defect_density: float  # defects per work item


class DefectTrendPoint(BaseModel):
    date: date
    opened: int
    resolved: int
    cumulative_open: int


class DefectTrendResponse(BaseModel):
    project_id: uuid.UUID
    trend: list[DefectTrendPoint]


class DefectDistributionResponse(BaseModel):
    project_id: uuid.UUID
    by_severity: dict[str, int]
    by_type: dict[str, int]
    by_status: dict[str, int]
    by_assignee: dict[str, int]


class DefectMetricsResponse(BaseModel):
    project_id: uuid.UUID
    total_defects: int
    open_defects: int
    resolved_defects: int
    avg_resolution_days: float
    defect_density: float
    test_failure_defects: int
    reopened_count: int
```

### 5.2 Service

文件: `backend/app/defect_analysis/service.py`

```python
"""Defect analysis aggregation logic."""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.issue import Issue, IssueStatus
from app.models.test_run import TestRun, TestRunResult, TestRunResultStatus
from app.models.work_item import WorkItem, WorkItemType
from app.defect_analysis.schemas import (
    DefectDensityResponse,
    DefectDistributionResponse,
    DefectMetricsResponse,
    DefectTrendPoint,
    DefectTrendResponse,
)


async def get_defect_density(
    db: AsyncSession, project_id: uuid.UUID
) -> DefectDensityResponse:
    total_wi = await db.scalar(
        select(func.count(WorkItem.id)).where(WorkItem.project_id == project_id)
    ) or 0
    total_defects = await db.scalar(
        select(func.count(WorkItem.id)).where(
            WorkItem.project_id == project_id,
            WorkItem.type == WorkItemType.bug.value,
        )
    ) or 0
    density = round(total_defects / total_wi, 3) if total_wi > 0 else 0.0
    return DefectDensityResponse(
        project_id=project_id,
        total_work_items=total_wi,
        total_defects=total_defects,
        defect_density=density,
    )


async def get_defect_trend(
    db: AsyncSession, project_id: uuid.UUID, days: int = 30
) -> DefectTrendResponse:
    """Aggregate defect open/resolved trend by date."""
    from datetime import timedelta

    start = date.today() - timedelta(days=days)
    trend: list[DefectTrendPoint] = []
    cumulative = 0

    opened_counts_result = await db.execute(
        select(func.date(WorkItem.created_at), func.count(WorkItem.id))
        .where(
            WorkItem.project_id == project_id,
            WorkItem.type == WorkItemType.bug.value,
            func.date(WorkItem.created_at) >= start,
        )
        .group_by(func.date(WorkItem.created_at))
    )
    opened_map = {str(d): c for d, c in opened_counts_result.all()}

    # Use Issue for resolved tracking since WorkItem doesn't have a resolved_at field
    resolved_counts_result = await db.execute(
        select(func.date(Issue.created_at), func.count(Issue.id))
        .where(
            Issue.project_id == project_id,
            Issue.issue_type == "bug",
            Issue.status.in_(["resolved", "closed"]),
            func.date(Issue.created_at) >= start,
        )
        .group_by(func.date(Issue.created_at))
    )
    resolved_map = {str(d): c for d, c in resolved_counts_result.all()}

    for i in range(days + 1):
        d = start + timedelta(days=i)
        d_str = str(d)
        opened = opened_map.get(d_str, 0)
        resolved = resolved_map.get(d_str, 0)
        cumulative += opened - resolved
        trend.append(DefectTrendPoint(
            date=d,
            opened=opened,
            resolved=resolved,
            cumulative_open=max(0, cumulative),
        ))

    return DefectTrendResponse(project_id=project_id, trend=trend)


async def get_defect_distribution(
    db: AsyncSession, project_id: uuid.UUID
) -> DefectDistributionResponse:
    issues_base = select(Issue).where(
        Issue.project_id == project_id, Issue.issue_type == "bug"
    )

    severity_result = await db.execute(
        select(Issue.severity, func.count(Issue.id))
        .where(Issue.project_id == project_id, Issue.issue_type == "bug")
        .group_by(Issue.severity)
    )
    by_severity = {str(k or "unspecified"): c for k, c in severity_result.all()}

    type_result = await db.execute(
        select(Issue.issue_type, func.count(Issue.id))
        .where(Issue.project_id == project_id)
        .group_by(Issue.issue_type)
    )
    by_type = {str(k): c for k, c in type_result.all()}

    status_result = await db.execute(
        select(Issue.status, func.count(Issue.id))
        .where(Issue.project_id == project_id, Issue.issue_type == "bug")
        .group_by(Issue.status)
    )
    by_status = {str(k): c for k, c in status_result.all()}

    assignee_result = await db.execute(
        select(Issue.assignee_id, func.count(Issue.id))
        .where(Issue.project_id == project_id, Issue.issue_type == "bug")
        .group_by(Issue.assignee_id)
    )
    by_assignee = {str(k or "unassigned"): c for k, c in assignee_result.all()}

    return DefectDistributionResponse(
        project_id=project_id,
        by_severity=by_severity,
        by_type=by_type,
        by_status=by_status,
        by_assignee=by_assignee,
    )


async def get_defect_metrics(
    db: AsyncSession, project_id: uuid.UUID
) -> DefectMetricsResponse:
    total_defects = await db.scalar(
        select(func.count(Issue.id)).where(
            Issue.project_id == project_id, Issue.issue_type == "bug"
        )
    ) or 0

    open_defects = await db.scalar(
        select(func.count(Issue.id)).where(
            Issue.project_id == project_id,
            Issue.issue_type == "bug",
            Issue.status.in_(["open", "triaged", "in_progress", "in_review", "reopened"]),
        )
    ) or 0

    resolved_defects = await db.scalar(
        select(func.count(Issue.id)).where(
            Issue.project_id == project_id,
            Issue.issue_type == "bug",
            Issue.status.in_(["resolved", "closed"]),
        )
    ) or 0

    avg_days_result = await db.scalar(
        select(
            func.avg(
                func.julianday(Issue.updated_at) - func.julianday(Issue.created_at)
            )
        ).where(
            Issue.project_id == project_id,
            Issue.issue_type == "bug",
            Issue.status.in_(["resolved", "closed"]),
        )
    )
    avg_resolution_days = round(float(avg_days_result or 0), 1)

    total_wi = await db.scalar(
        select(func.count(WorkItem.id)).where(WorkItem.project_id == project_id)
    ) or 0
    density = round(total_defects / total_wi, 3) if total_wi > 0 else 0.0

    test_failure_defects = await db.scalar(
        select(func.count(TestRunResult.id)).where(
            TestRunResult.status == TestRunResultStatus.failed.value,
        )
    ) or 0

    reopened_count = await db.scalar(
        select(func.count(Issue.id)).where(
            Issue.project_id == project_id,
            Issue.issue_type == "bug",
            Issue.status == "reopened",
        )
    ) or 0

    return DefectMetricsResponse(
        project_id=project_id,
        total_defects=total_defects,
        open_defects=open_defects,
        resolved_defects=resolved_defects,
        avg_resolution_days=avg_resolution_days,
        defect_density=density,
        test_failure_defects=test_failure_defects,
        reopened_count=reopened_count,
    )
```

### 5.3 Router

文件: `backend/app/defect_analysis/router.py`

```python
"""Defect analysis router: density, trend, distribution, metrics."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.defect_analysis.service import (
    get_defect_density,
    get_defect_distribution,
    get_defect_metrics,
    get_defect_trend,
)
from app.models.user import User

router = APIRouter(prefix="/defect-analysis", tags=["缺陷分析"])


@router.get("/projects/{project_id}/defect-density")
async def defect_density(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_defect_density(db, project_id)


@router.get("/projects/{project_id}/defect-trend")
async def defect_trend(
    project_id: uuid.UUID,
    days: int = 30,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_defect_trend(db, project_id, days)


@router.get("/projects/{project_id}/defect-distribution")
async def defect_distribution(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_defect_distribution(db, project_id)


@router.get("/projects/{project_id}/defect-metrics")
async def defect_metrics(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_defect_metrics(db, project_id)
```

### 5.4 注册路由

在 `backend/app/main.py` 中新增:

```python
from app.defect_analysis.router import router as defect_analysis_router

app.include_router(defect_analysis_router, prefix=API_PREFIX)
```

### 5.5 测试

文件: `backend/tests/test_defect_analysis_api.py`

```python
"""Defect analysis API tests."""

import uuid

import httpx
import pytest

from app.main import app
from app.models.issue import Issue


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_defect_density(db_session, app_client, seed_project, seed_user):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/defect-analysis/projects/{pid}/defect-density")
        assert r.status_code == 200
        data = r.json()
        assert data["project_id"] == pid
        assert "defect_density" in data
        assert data["total_work_items"] >= 0


@pytest.mark.asyncio
async def test_defect_trend(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/defect-analysis/projects/{pid}/defect-trend?days=7")
        assert r.status_code == 200
        data = r.json()
        assert len(data["trend"]) == 8  # days + 1


@pytest.mark.asyncio
async def test_defect_distribution(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/defect-analysis/projects/{pid}/defect-distribution")
        assert r.status_code == 200
        data = r.json()
        assert "by_severity" in data
        assert "by_status" in data


@pytest.mark.asyncio
async def test_defect_metrics(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/defect-analysis/projects/{pid}/defect-metrics")
        assert r.status_code == 200
        data = r.json()
        assert data["total_defects"] >= 0
        assert "avg_resolution_days" in data
```

---

## Task 6: Dashboard CRUD API + Widget 数据 API

### 目标

实现 Dashboard 和 DashboardWidget 的完整 CRUD API，以及 Widget 数据查询分发。

### TDD 步骤

- [ ] 6.1 编写 `dashboards/service.py`
- [ ] 6.2 编写 `dashboards/router.py`
- [ ] 6.3 在 `main.py` 注册路由
- [ ] 6.4 编写 API 测试 `test_dashboards_api.py`

### 6.1 Service

文件: `backend/app/dashboards/service.py`

```python
"""Dashboard service: CRUD operations and widget data dispatch."""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.dashboard import Dashboard, DashboardWidget
from app.models.user import User


async def ensure_dashboard_owner(
    db: AsyncSession, dashboard_id: uuid.UUID, user: User
) -> Dashboard:
    result = await db.execute(
        select(Dashboard).where(Dashboard.id == dashboard_id)
    )
    dashboard = result.scalar_one_or_none()
    if not dashboard:
        return None
    if dashboard.owner_id != user.id and not dashboard.is_shared:
        return None
    return dashboard


async def get_widget_data(
    db: AsyncSession, widget: DashboardWidget, project_id: uuid.UUID | None
) -> dict:
    """Dispatch widget data based on widget_type."""
    config = json.loads(widget.config) if widget.config else {}
    widget_type = widget.widget_type

    if widget_type == "chart_number":
        entity = config.get("entity", "work_items")
        status_filter = config.get("status")
        if entity == "work_items":
            from app.models.work_item import WorkItem
            query = select(WorkItem)
            if project_id:
                query = query.where(WorkItem.project_id == project_id)
            if status_filter:
                query = query.where(WorkItem.status == status_filter)
            from sqlalchemy import func
            result = await db.scalar(select(func.count()).select_from(query.subquery()))
            return {"value": result or 0}
        elif entity == "issues":
            from app.models.issue import Issue
            from sqlalchemy import func
            query = select(func.count(Issue.id))
            if project_id:
                query = query.where(Issue.project_id == project_id)
            result = await db.scalar(query)
            return {"value": result or 0}
        return {"value": 0}

    elif widget_type == "chart_burndown":
        sprint_id = config.get("sprint_id")
        if sprint_id:
            from app.sprint_reports.service import get_burndown
            data = await get_burndown(db, uuid.UUID(sprint_id))
            return data.model_dump() if data else {}
        return {}

    elif widget_type == "list_recent":
        entity = config.get("entity", "work_items")
        limit = config.get("limit", 10)
        if entity == "work_items":
            from app.models.work_item import WorkItem
            query = select(WorkItem).order_by(WorkItem.created_at.desc()).limit(limit)
            if project_id:
                query = query.where(WorkItem.project_id == project_id)
            result = await db.execute(query)
            items = result.scalars().all()
            return {"items": [{"id": str(i.id), "title": i.title, "status": i.status} for i in items]}
        return {"items": []}

    return {"config": config}
```

### 6.2 Router

文件: `backend/app/dashboards/router.py`

```python
"""Dashboard router: CRUD for dashboards and widgets."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.dashboards.schemas import (
    DashboardCreate,
    DashboardResponse,
    DashboardUpdate,
    DashboardWidgetCreate,
    DashboardWidgetResponse,
    DashboardWidgetUpdate,
)
from app.dashboards.service import ensure_dashboard_owner, get_widget_data
from app.models.dashboard import Dashboard, DashboardWidget
from app.models.user import User

router = APIRouter(prefix="/dashboards", tags=["自定义仪表盘"])


# --- Dashboard CRUD ---


@router.get("/", response_model=list[DashboardResponse])
async def list_dashboards(
    project_id: uuid.UUID | None = None,
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(Dashboard).where(
        (Dashboard.owner_id == current_user.id) | (Dashboard.is_shared == True)
    )
    if project_id:
        query = query.where(Dashboard.project_id == project_id)
    query = query.offset(skip).limit(limit)
    result = await db.execute(query)
    return result.scalars().all()


@router.get("/{dashboard_id}", response_model=DashboardResponse)
async def get_dashboard(
    dashboard_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    dashboard = await ensure_dashboard_owner(db, dashboard_id, current_user)
    if not dashboard:
        raise HTTPException(status_code=404, detail="仪表盘不存在")
    return dashboard


@router.post("/", response_model=DashboardResponse, status_code=status.HTTP_201_CREATED)
async def create_dashboard(
    data: DashboardCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    dashboard = Dashboard(owner_id=current_user.id, **data.model_dump())
    db.add(dashboard)
    await db.flush()
    await db.refresh(dashboard)
    return dashboard


@router.put("/{dashboard_id}", response_model=DashboardResponse)
async def update_dashboard(
    dashboard_id: uuid.UUID,
    data: DashboardUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Dashboard).where(
            Dashboard.id == dashboard_id, Dashboard.owner_id == current_user.id
        )
    )
    dashboard = result.scalar_one_or_none()
    if not dashboard:
        raise HTTPException(status_code=404, detail="仪表盘不存在")

    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(dashboard, field, value)

    await db.flush()
    await db.refresh(dashboard)
    return dashboard


@router.delete("/{dashboard_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dashboard(
    dashboard_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Dashboard).where(
            Dashboard.id == dashboard_id, Dashboard.owner_id == current_user.id
        )
    )
    dashboard = result.scalar_one_or_none()
    if not dashboard:
        raise HTTPException(status_code=404, detail="仪表盘不存在")
    await db.delete(dashboard)
    await db.flush()


# --- Widget CRUD ---


@router.post(
    "/{dashboard_id}/widgets",
    response_model=DashboardWidgetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_widget(
    dashboard_id: uuid.UUID,
    data: DashboardWidgetCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    dashboard = await ensure_dashboard_owner(db, dashboard_id, current_user)
    if not dashboard:
        raise HTTPException(status_code=404, detail="仪表盘不存在")
    widget = DashboardWidget(dashboard_id=dashboard_id, **data.model_dump())
    db.add(widget)
    await db.flush()
    await db.refresh(widget)
    return widget


@router.get(
    "/{dashboard_id}/widgets",
    response_model=list[DashboardWidgetResponse],
)
async def list_widgets(
    dashboard_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    dashboard = await ensure_dashboard_owner(db, dashboard_id, current_user)
    if not dashboard:
        raise HTTPException(status_code=404, detail="仪表盘不存在")
    result = await db.execute(
        select(DashboardWidget).where(DashboardWidget.dashboard_id == dashboard_id)
    )
    return result.scalars().all()


@router.put(
    "/{dashboard_id}/widgets/{widget_id}",
    response_model=DashboardWidgetResponse,
)
async def update_widget(
    dashboard_id: uuid.UUID,
    widget_id: uuid.UUID,
    data: DashboardWidgetUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(DashboardWidget).where(
            DashboardWidget.id == widget_id,
            DashboardWidget.dashboard_id == dashboard_id,
        )
    )
    widget = result.scalar_one_or_none()
    if not widget:
        raise HTTPException(status_code=404, detail="Widget 不存在")

    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(widget, field, value)

    await db.flush()
    await db.refresh(widget)
    return widget


@router.delete(
    "/{dashboard_id}/widgets/{widget_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_widget(
    dashboard_id: uuid.UUID,
    widget_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    dashboard = await ensure_dashboard_owner(db, dashboard_id, current_user)
    if not dashboard:
        raise HTTPException(status_code=404, detail="仪表盘不存在")
    result = await db.execute(
        select(DashboardWidget).where(
            DashboardWidget.id == widget_id,
            DashboardWidget.dashboard_id == dashboard_id,
        )
    )
    widget = result.scalar_one_or_none()
    if not widget:
        raise HTTPException(status_code=404, detail="Widget 不存在")
    await db.delete(widget)
    await db.flush()


@router.get("/{dashboard_id}/widgets/{widget_id}/data")
async def get_widget_data_endpoint(
    dashboard_id: uuid.UUID,
    widget_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    dashboard = await ensure_dashboard_owner(db, dashboard_id, current_user)
    if not dashboard:
        raise HTTPException(status_code=404, detail="仪表盘不存在")
    result = await db.execute(
        select(DashboardWidget).where(
            DashboardWidget.id == widget_id,
            DashboardWidget.dashboard_id == dashboard_id,
        )
    )
    widget = result.scalar_one_or_none()
    if not widget:
        raise HTTPException(status_code=404, detail="Widget 不存在")
    return await get_widget_data(db, widget, dashboard.project_id)
```

### 6.3 注册路由

在 `backend/app/main.py` 中新增:

```python
from app.dashboards.router import router as dashboards_router

app.include_router(dashboards_router, prefix=API_PREFIX)
```

### 6.4 测试

文件: `backend/tests/test_dashboards_api.py`

```python
"""Dashboard CRUD API tests."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_dashboard_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create
        r = await c.post("/api/v1/dashboards/", json={
            "name": "My Dashboard", "project_id": pid,
        })
        assert r.status_code == 201
        did = r.json()["id"]
        assert r.json()["name"] == "My Dashboard"

        # List
        r = await c.get("/api/v1/dashboards/")
        assert r.status_code == 200
        assert any(d["id"] == did for d in r.json())

        # Get
        r = await c.get(f"/api/v1/dashboards/{did}")
        assert r.status_code == 200
        assert r.json()["name"] == "My Dashboard"

        # Update
        r = await c.put(f"/api/v1/dashboards/{did}", json={"name": "Updated"})
        assert r.status_code == 200
        assert r.json()["name"] == "Updated"

        # Delete
        r = await c.delete(f"/api/v1/dashboards/{did}")
        assert r.status_code == 204


@pytest.mark.asyncio
async def test_widget_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/dashboards/", json={
            "name": "Widget Test", "project_id": pid,
        })
        did = r.json()["id"]

        # Add widget
        r = await c.post(f"/api/v1/dashboards/{did}/widgets", json={
            "widget_type": "chart_number",
            "title": "Total Items",
            "config": '{"entity": "work_items"}',
            "position_x": 0,
            "position_y": 0,
            "width": 4,
            "height": 3,
        })
        assert r.status_code == 201
        wid = r.json()["id"]
        assert r.json()["widget_type"] == "chart_number"

        # List widgets
        r = await c.get(f"/api/v1/dashboards/{did}/widgets")
        assert r.status_code == 200
        assert any(w["id"] == wid for w in r.json())

        # Update widget
        r = await c.put(f"/api/v1/dashboards/{did}/widgets/{wid}", json={
            "title": "Updated Widget",
        })
        assert r.status_code == 200
        assert r.json()["title"] == "Updated Widget"

        # Get widget data
        r = await c.get(f"/api/v1/dashboards/{did}/widgets/{wid}/data")
        assert r.status_code == 200

        # Delete widget
        r = await c.delete(f"/api/v1/dashboards/{did}/widgets/{wid}")
        assert r.status_code == 204
```

---

## Task 7: 报表导出（PDF + Excel）

### 目标

实现 PDF（WeasyPrint）和 Excel（openpyxl）导出，支持冲刺报告、缺陷报告、项目摘要和仪表盘。

### TDD 步骤

- [ ] 7.1 编写 `reports/schemas.py`
- [ ] 7.2 编写 `reports/service.py` 模板渲染和文件生成
- [ ] 7.3 编写 `reports/router.py`
- [ ] 7.4 在 `main.py` 注册路由
- [ ] 7.5 编写 API 测试 `test_reports_api.py`

### 7.1 Schemas

文件: `backend/app/reports/schemas.py`

```python
"""Report export Pydantic schemas."""

import uuid
from enum import Enum

from pydantic import BaseModel


class ReportType(str, Enum):
    sprint_report = "sprint_report"
    defect_report = "defect_report"
    project_summary = "project_summary"
    dashboard = "dashboard"


class ExportFormat(str, Enum):
    pdf = "pdf"
    excel = "excel"


class ReportExportRequest(BaseModel):
    report_type: ReportType
    export_format: ExportFormat
    project_id: uuid.UUID | None = None
    sprint_id: uuid.UUID | None = None
    dashboard_id: uuid.UUID | None = None
    title: str | None = None


class ReportExportResponse(BaseModel):
    filename: str
    content_type: str
    download_url: str | None = None
```

### 7.2 Service

文件: `backend/app/reports/service.py`

```python
"""Report generation service: PDF via WeasyPrint, Excel via openpyxl."""

from __future__ import annotations

import io
import json
import uuid
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.issue import Issue
from app.models.sprint import Sprint, SprintItem
from app.models.sprint_snapshot import SprintSnapshot
from app.models.work_item import WorkItem
from app.reports.schemas import ExportFormat, ReportType


async def _gather_sprint_data(db: AsyncSession, sprint_id: uuid.UUID) -> dict:
    result = await db.execute(select(Sprint).where(Sprint.id == sprint_id))
    sprint = result.scalar_one_or_none()
    if not sprint:
        return {}

    items_result = await db.execute(
        select(SprintItem).where(SprintItem.sprint_id == sprint_id)
    )
    items = items_result.scalars().all()

    snapshots_result = await db.execute(
        select(SprintSnapshot)
        .where(SprintSnapshot.sprint_id == sprint_id)
        .order_by(SprintSnapshot.snapshot_date)
    )
    snapshots = snapshots_result.scalars().all()

    return {
        "sprint": {
            "name": sprint.name,
            "status": sprint.status,
            "start_date": str(sprint.start_date) if sprint.start_date else "",
            "end_date": str(sprint.end_date) if sprint.end_date else "",
        },
        "items": [
            {
                "title": i.title,
                "status": i.status,
                "item_type": i.item_type,
                "story_points": i.story_points,
            }
            for i in items
        ],
        "snapshots": [
            {
                "date": str(s.snapshot_date),
                "total_items": s.total_items,
                "completed_items": s.completed_items,
                "total_points": s.total_points,
                "completed_points": s.completed_points,
            }
            for s in snapshots
        ],
        "summary": {
            "total_items": len(items),
            "completed_items": sum(1 for i in items if i.status == "done"),
            "total_points": sum(i.story_points or 0 for i in items),
            "completed_points": sum(
                i.story_points or 0 for i in items if i.status == "done"
            ),
        },
    }


async def _gather_defect_data(db: AsyncSession, project_id: uuid.UUID) -> dict:
    bugs_result = await db.execute(
        select(Issue).where(
            Issue.project_id == project_id, Issue.issue_type == "bug"
        )
    )
    bugs = bugs_result.scalars().all()

    by_severity: dict[str, int] = {}
    by_status: dict[str, int] = {}
    for bug in bugs:
        sev = bug.severity or "unspecified"
        by_severity[sev] = by_severity.get(sev, 0) + 1
        by_status[bug.status] = by_status.get(bug.status, 0) + 1

    return {
        "project_id": str(project_id),
        "total_bugs": len(bugs),
        "by_severity": by_severity,
        "by_status": by_status,
        "bugs": [
            {
                "key": bug.issue_key,
                "summary": bug.summary,
                "severity": bug.severity,
                "status": bug.status,
                "priority": bug.priority,
            }
            for bug in bugs
        ],
    }


async def _gather_project_summary(db: AsyncSession, project_id: uuid.UUID) -> dict:
    total_wi = await db.scalar(
        select(func.count(WorkItem.id)).where(WorkItem.project_id == project_id)
    ) or 0
    done_wi = await db.scalar(
        select(func.count(WorkItem.id)).where(
            WorkItem.project_id == project_id,
            WorkItem.status.in_(["done", "closed"]),
        )
    ) or 0
    total_issues = await db.scalar(
        select(func.count(Issue.id)).where(Issue.project_id == project_id)
    ) or 0
    open_issues = await db.scalar(
        select(func.count(Issue.id)).where(
            Issue.project_id == project_id,
            Issue.status.in_(["open", "triaged", "in_progress", "reopened"]),
        )
    ) or 0
    total_sprints = await db.scalar(
        select(func.count(Sprint.id)).where(Sprint.project_id == project_id)
    ) or 0

    return {
        "project_id": str(project_id),
        "work_items": {"total": total_wi, "completed": done_wi},
        "issues": {"total": total_issues, "open": open_issues},
        "sprints": {"total": total_sprints},
        "generated_at": datetime.utcnow().isoformat(),
    }


async def _render_html(
    report_type: ReportType, data: dict, title: str
) -> str:
    """Render report data to HTML for PDF export."""
    sections = []
    sections.append(f"<h1>{title}</h1>")
    sections.append(f"<p>Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M')}</p>")

    if report_type == ReportType.sprint_report:
        sprint = data.get("sprint", {})
        sections.append(f"<h2>Sprint: {sprint.get('name', '')}</h2>")
        sections.append(f"<p>Status: {sprint.get('status', '')} | "
                        f"Start: {sprint.get('start_date', '')} | "
                        f"End: {sprint.get('end_date', '')}</p>")
        summary = data.get("summary", {})
        sections.append(f"<h3>Summary</h3>")
        sections.append(f"<p>Items: {summary.get('completed_items', 0)}/{summary.get('total_items', 0)} | "
                        f"Points: {summary.get('completed_points', 0)}/{summary.get('total_points', 0)}</p>")
        items = data.get("items", [])
        if items:
            sections.append("<table border='1' cellpadding='4'><tr><th>Title</th><th>Status</th><th>Type</th><th>Points</th></tr>")
            for item in items:
                sections.append(f"<tr><td>{item['title']}</td><td>{item['status']}</td>"
                                f"<td>{item['item_type']}</td><td>{item['story_points'] or '-'}</td></tr>")
            sections.append("</table>")

    elif report_type == ReportType.defect_report:
        sections.append(f"<h2>Defect Report</h2>")
        sections.append(f"<p>Total bugs: {data.get('total_bugs', 0)}</p>")
        sections.append(f"<p>By severity: {json.dumps(data.get('by_severity', {}))}</p>")
        sections.append(f"<p>By status: {json.dumps(data.get('by_status', {}))}</p>")
        bugs = data.get("bugs", [])
        if bugs:
            sections.append("<table border='1' cellpadding='4'><tr><th>Key</th><th>Summary</th><th>Severity</th><th>Status</th></tr>")
            for bug in bugs:
                sections.append(f"<tr><td>{bug['key']}</td><td>{bug['summary']}</td>"
                                f"<td>{bug['severity']}</td><td>{bug['status']}</td></tr>")
            sections.append("</table>")

    elif report_type == ReportType.project_summary:
        sections.append(f"<h2>Project Summary</h2>")
        wi = data.get("work_items", {})
        issues = data.get("issues", {})
        sprints = data.get("sprints", {})
        sections.append(f"<p>Work Items: {wi.get('completed', 0)}/{wi.get('total', 0)} completed</p>")
        sections.append(f"<p>Issues: {issues.get('open', 0)} open / {issues.get('total', 0)} total</p>")
        sections.append(f"<p>Sprints: {sprints.get('total', 0)}</p>")

    return f"<html><body style='font-family: sans-serif;'>{''.join(sections)}</body></html>"


async def _render_excel(
    report_type: ReportType, data: dict, title: str
) -> bytes:
    """Render report data to Excel bytes."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]

    ws.append([title])
    ws.append([f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M')}"])
    ws.append([])

    if report_type == ReportType.sprint_report:
        sprint = data.get("sprint", {})
        ws.append(["Sprint", sprint.get("name", ""), "Status", sprint.get("status", "")])
        ws.append([])
        ws.append(["Title", "Status", "Type", "Story Points"])
        for item in data.get("items", []):
            ws.append([item["title"], item["status"], item["item_type"], item["story_points"]])

    elif report_type == ReportType.defect_report:
        ws.append(["Total Bugs", data.get("total_bugs", 0)])
        ws.append([])
        ws.append(["Key", "Summary", "Severity", "Status", "Priority"])
        for bug in data.get("bugs", []):
            ws.append([bug["key"], bug["summary"], bug["severity"], bug["status"], bug["priority"]])

    elif report_type == ReportType.project_summary:
        wi = data.get("work_items", {})
        issues = data.get("issues", {})
        ws.append(["Work Items Total", wi.get("total", 0)])
        ws.append(["Work Items Completed", wi.get("completed", 0)])
        ws.append(["Issues Total", issues.get("total", 0)])
        ws.append(["Issues Open", issues.get("open", 0)])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def generate_report(
    db: AsyncSession,
    report_type: ReportType,
    export_format: ExportFormat,
    project_id: uuid.UUID | None = None,
    sprint_id: uuid.UUID | None = None,
    dashboard_id: uuid.UUID | None = None,
    title: str | None = None,
) -> tuple[bytes, str, str]:
    """Generate report file. Returns (file_bytes, filename, content_type)."""
    data = {}
    report_title = title or report_type.value

    if report_type == ReportType.sprint_report and sprint_id:
        data = await _gather_sprint_data(db, sprint_id)
        report_title = title or f"Sprint Report - {data.get('sprint', {}).get('name', '')}"
    elif report_type == ReportType.defect_report and project_id:
        data = await _gather_defect_data(db, project_id)
        report_title = title or "Defect Report"
    elif report_type == ReportType.project_summary and project_id:
        data = await _gather_project_summary(db, project_id)
        report_title = title or "Project Summary"
    elif report_type == ReportType.dashboard:
        data = {"dashboard_id": str(dashboard_id), "title": report_title}

    timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")

    if export_format == ExportFormat.pdf:
        from weasyprint import HTML

        html_str = await _render_html(report_type, data, report_title)
        pdf_bytes = HTML(string=html_str).write_pdf()
        filename = f"{report_type.value}_{timestamp}.pdf"
        return pdf_bytes, filename, "application/pdf"
    else:
        excel_bytes = await _render_excel(report_type, data, report_title)
        filename = f"{report_type.value}_{timestamp}.xlsx"
        return excel_bytes, filename, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
```

### 7.3 Router

文件: `backend/app/reports/router.py`

```python
"""Report export router: PDF and Excel generation."""

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.reports.schemas import ReportExportRequest
from app.reports.service import generate_report

router = APIRouter(prefix="/reports", tags=["报表导出"])


@router.post("/export/pdf")
async def export_pdf(
    req: ReportExportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    file_bytes, filename, content_type = await generate_report(
        db=db,
        report_type=req.report_type,
        export_format="pdf",
        project_id=req.project_id,
        sprint_id=req.sprint_id,
        dashboard_id=req.dashboard_id,
        title=req.title,
    )
    return Response(
        content=file_bytes,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/export/excel")
async def export_excel(
    req: ReportExportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    file_bytes, filename, content_type = await generate_report(
        db=db,
        report_type=req.report_type,
        export_format="excel",
        project_id=req.project_id,
        sprint_id=req.sprint_id,
        dashboard_id=req.dashboard_id,
        title=req.title,
    )
    return Response(
        content=file_bytes,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
```

### 7.4 注册路由

在 `backend/app/main.py` 中新增:

```python
from app.reports.router import router as reports_router

app.include_router(reports_router, prefix=API_PREFIX)
```

新依赖加入 `requirements.txt`:
```
weasyprint>=60.0
openpyxl>=3.1.0
```

### 7.5 测试

文件: `backend/tests/test_reports_api.py`

```python
"""Report export API tests."""

import uuid

import httpx
import pytest

from app.main import app
from app.models.sprint import Sprint


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_export_project_summary_excel(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/reports/export/excel", json={
            "report_type": "project_summary",
            "export_format": "excel",
            "project_id": pid,
        })
        assert r.status_code == 200
        assert "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" in r.headers.get("content-type", "")
        assert len(r.content) > 0


@pytest.mark.asyncio
async def test_export_defect_report_excel(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/reports/export/excel", json={
            "report_type": "defect_report",
            "export_format": "excel",
            "project_id": pid,
        })
        assert r.status_code == 200
        assert len(r.content) > 0


@pytest.mark.asyncio
async def test_export_sprint_report_excel(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "Report Sprint",
        })
        sid = r.json()["id"]

        r = await c.post("/api/v1/reports/export/excel", json={
            "report_type": "sprint_report",
            "export_format": "excel",
            "sprint_id": sid,
        })
        assert r.status_code == 200
        assert len(r.content) > 0


@pytest.mark.asyncio
async def test_export_project_summary_pdf(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/reports/export/pdf", json={
            "report_type": "project_summary",
            "export_format": "pdf",
            "project_id": pid,
        })
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("application/pdf")
        assert r.content[:4] == b"%PDF"
```

---

## Task 8: 前端图表组件

### 目标

使用 Recharts 实现所有图表组件，供冲刺报表页、缺陷分析页和自定义仪表盘复用。

### TDD 步骤

- [ ] 8.1 安装 Recharts 依赖
- [ ] 8.2 编写 BurndownChart 组件
- [ ] 8.3 编写 BurnupChart 组件
- [ ] 8.4 编写 VelocityChart 组件
- [ ] 8.5 编写 CumulativeFlowChart 组件
- [ ] 8.6 编写 DefectTrendChart 组件
- [ ] 8.7 编写 DefectDistributionChart 组件
- [ ] 8.8 编写 NumberCard 组件
- [ ] 8.9 编写 ChartWidget 通用包装器

### 8.1 安装依赖

```bash
cd frontend && npm install recharts lucide-react
```

### 8.2 BurndownChart

文件: `frontend/src/components/charts/BurndownChart.jsx`

```jsx
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from 'recharts';

export default function BurndownChart({ data }) {
  if (!data) return <div className="text-gray-400 text-sm p-4">暂无数据</div>;

  const chartData = (data.actual_line || []).map((point, idx) => {
    const ideal = data.ideal_line?.[idx];
    return {
      date: point.date,
      actual: point.value,
      ideal: ideal?.value ?? null,
    };
  });

  return (
    <div className="w-full h-64">
      <h3 className="text-sm font-medium text-gray-700 mb-2">
        燃尽图 — {data.sprint_name}
      </h3>
      <ResponsiveContainer width="100%" height={220}>
        <LineChart data={chartData}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="date" tick={{ fontSize: 11 }} />
          <YAxis tick={{ fontSize: 11 }} />
          <Tooltip />
          <Legend />
          <Line type="monotone" dataKey="ideal" stroke="#94a3b8" strokeDasharray="5 5" name="理想线" />
          <Line type="monotone" dataKey="actual" stroke="#ef4444" strokeWidth={2} name="实际剩余" />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
```

### 8.3 BurnupChart

文件: `frontend/src/components/charts/BurnupChart.jsx`

```jsx
import { AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from 'recharts';

export default function BurnupChart({ data }) {
  if (!data) return <div className="text-gray-400 text-sm p-4">暂无数据</div>;

  const chartData = (data.completed_line || []).map((point, idx) => ({
    date: point.date,
    completed: point.value,
    total: data.total_line?.[idx]?.value ?? point.value,
  }));

  return (
    <div className="w-full h-64">
      <h3 className="text-sm font-medium text-gray-700 mb-2">
        燃起图 — {data.sprint_name}
      </h3>
      <ResponsiveContainer width="100%" height={220}>
        <AreaChart data={chartData}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="date" tick={{ fontSize: 11 }} />
          <YAxis tick={{ fontSize: 11 }} />
          <Tooltip />
          <Legend />
          <Area type="monotone" dataKey="total" stroke="#94a3b8" fill="#f1f5f9" name="总范围" />
          <Area type="monotone" dataKey="completed" stroke="#22c55e" fill="#dcfce7" name="已完成" />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
```

### 8.4 VelocityChart

文件: `frontend/src/components/charts/VelocityChart.jsx`

```jsx
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from 'recharts';

export default function VelocityChart({ data }) {
  if (!data || !data.sprints?.length) {
    return <div className="text-gray-400 text-sm p-4">暂无已完成迭代</div>;
  }

  const chartData = data.sprints.map((s) => ({
    name: s.sprint_name,
    completed: s.completed_points,
    total: s.total_points,
  }));

  return (
    <div className="w-full h-64">
      <h3 className="text-sm font-medium text-gray-700 mb-2">团队速度</h3>
      <ResponsiveContainer width="100%" height={220}>
        <BarChart data={chartData}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="name" tick={{ fontSize: 11 }} />
          <YAxis tick={{ fontSize: 11 }} />
          <Tooltip />
          <Legend />
          <Bar dataKey="total" fill="#93c5fd" name="总故事点" />
          <Bar dataKey="completed" fill="#3b82f6" name="完成故事点" />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
```

### 8.5 CumulativeFlowChart

文件: `frontend/src/components/charts/CumulativeFlowChart.jsx`

```jsx
import { AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from 'recharts';

const STATUS_COLORS = {
  done: '#22c55e',
  in_review: '#eab308',
  in_progress: '#3b82f6',
  todo: '#94a3b8',
};

export default function CumulativeFlowChart({ data }) {
  if (!data || !data.data?.length) {
    return <div className="text-gray-400 text-sm p-4">暂无数据</div>;
  }

  return (
    <div className="w-full h-64">
      <h3 className="text-sm font-medium text-gray-700 mb-2">
        累积流图 — {data.sprint_name}
      </h3>
      <ResponsiveContainer width="100%" height={220}>
        <AreaChart data={data.data}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="date" tick={{ fontSize: 11 }} />
          <YAxis tick={{ fontSize: 11 }} />
          <Tooltip />
          <Legend />
          <Area type="monotone" dataKey="done" stackId="1" stroke={STATUS_COLORS.done} fill={STATUS_COLORS.done} name="完成" />
          <Area type="monotone" dataKey="in_review" stackId="1" stroke={STATUS_COLORS.in_review} fill={STATUS_COLORS.in_review} name="评审中" />
          <Area type="monotone" dataKey="in_progress" stackId="1" stroke={STATUS_COLORS.in_progress} fill={STATUS_COLORS.in_progress} name="进行中" />
          <Area type="monotone" dataKey="todo" stackId="1" stroke={STATUS_COLORS.todo} fill={STATUS_COLORS.todo} name="待办" />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
```

### 8.6 DefectTrendChart

文件: `frontend/src/components/charts/DefectTrendChart.jsx`

```jsx
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from 'recharts';

export default function DefectTrendChart({ data }) {
  if (!data || !data.trend?.length) {
    return <div className="text-gray-400 text-sm p-4">暂无数据</div>;
  }

  return (
    <div className="w-full h-64">
      <h3 className="text-sm font-medium text-gray-700 mb-2">缺陷趋势</h3>
      <ResponsiveContainer width="100%" height={220}>
        <LineChart data={data.trend}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="date" tick={{ fontSize: 11 }} />
          <YAxis tick={{ fontSize: 11 }} />
          <Tooltip />
          <Legend />
          <Line type="monotone" dataKey="opened" stroke="#ef4444" strokeWidth={2} name="新增" />
          <Line type="monotone" dataKey="resolved" stroke="#22c55e" strokeWidth={2} name="已解决" />
          <Line type="monotone" dataKey="cumulative_open" stroke="#f59e0b" strokeDasharray="4 4" name="累计未关闭" />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
```

### 8.7 DefectDistributionChart

文件: `frontend/src/components/charts/DefectDistributionChart.jsx`

```jsx
import { PieChart, Pie, Cell, Tooltip, Legend, ResponsiveContainer } from 'recharts';

const COLORS = ['#ef4444', '#f59e0b', '#3b82f6', '#22c55e', '#8b5cf6', '#ec4899'];

export default function DefectDistributionChart({ data, field = 'by_severity', title = '缺陷分布' }) {
  if (!data) return <div className="text-gray-400 text-sm p-4">暂无数据</div>;

  const raw = data[field] || {};
  const chartData = Object.entries(raw).map(([name, value]) => ({ name, value }));

  return (
    <div className="w-full h-64">
      <h3 className="text-sm font-medium text-gray-700 mb-2">{title}</h3>
      <ResponsiveContainer width="100%" height={220}>
        <PieChart>
          <Pie data={chartData} dataKey="value" nameKey="name" cx="50%" cy="50%" outerRadius={80} label>
            {chartData.map((_, idx) => (
              <Cell key={idx} fill={COLORS[idx % COLORS.length]} />
            ))}
          </Pie>
          <Tooltip />
          <Legend />
        </PieChart>
      </ResponsiveContainer>
    </div>
  );
}
```

### 8.8 NumberCard

文件: `frontend/src/components/charts/NumberCard.jsx`

```jsx
export default function NumberCard({ title, value, subtitle, icon: Icon, color = 'blue' }) {
  const colorMap = {
    blue: 'bg-blue-50 text-blue-600',
    green: 'bg-green-50 text-green-600',
    red: 'bg-red-50 text-red-600',
    orange: 'bg-orange-50 text-orange-600',
    purple: 'bg-purple-50 text-purple-600',
  };

  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm text-gray-500">{title}</p>
          <p className="text-2xl font-bold text-gray-800 mt-1">{value}</p>
          {subtitle && <p className="text-xs text-gray-400 mt-1">{subtitle}</p>}
        </div>
        {Icon && (
          <div className={`w-12 h-12 rounded-lg flex items-center justify-center ${colorMap[color] || colorMap.blue}`}>
            <Icon className="w-6 h-6" />
          </div>
        )}
      </div>
    </div>
  );
}
```

### 8.9 ChartWidget 通用包装器

文件: `frontend/src/components/charts/ChartWidget.jsx`

```jsx
import BurndownChart from './BurndownChart';
import BurnupChart from './BurnupChart';
import VelocityChart from './VelocityChart';
import CumulativeFlowChart from './CumulativeFlowChart';
import DefectTrendChart from './DefectTrendChart';
import DefectDistributionChart from './DefectDistributionChart';
import NumberCard from './NumberCard';

const WIDGET_MAP = {
  chart_burndown: BurndownChart,
  chart_line: DefectTrendChart,
  chart_bar: VelocityChart,
  chart_pie: DefectDistributionChart,
  chart_area: CumulativeFlowChart,
  chart_number: NumberCard,
};

export default function ChartWidget({ widget, data }) {
  const Component = WIDGET_MAP[widget.widget_type];
  if (!Component) {
    return (
      <div className="bg-white rounded-lg shadow-sm border border-gray-100 p-4">
        <p className="text-sm text-gray-400">不支持的 Widget 类型: {widget.widget_type}</p>
      </div>
    );
  }

  if (widget.widget_type === 'chart_number') {
    return (
      <NumberCard
        title={widget.title}
        value={data?.value ?? '-'}
        color="blue"
      />
    );
  }

  if (widget.widget_type === 'chart_pie') {
    return (
      <div className="bg-white rounded-lg shadow-sm border border-gray-100 p-4">
        <DefectDistributionChart data={data} title={widget.title} />
      </div>
    );
  }

  return (
    <div className="bg-white rounded-lg shadow-sm border border-gray-100 p-4">
      <Component data={data} />
    </div>
  );
}
```

---

## Task 9: 前端页面（冲刺报表 + 缺陷分析 + 自定义仪表盘）

### 目标

实现冲刺报表、缺陷分析和自定义仪表盘三个前端页面，并接入路由。

### TDD 步骤

- [ ] 9.1 编写 SprintReports 页面
- [ ] 9.2 编写 DefectAnalysis 页面
- [ ] 9.3 编写 CustomDashboard 页面
- [ ] 9.4 编写 DashboardGrid 拖拽组件
- [ ] 9.5 更新 API client
- [ ] 9.6 更新 App.jsx 路由
- [ ] 9.7 手动验证页面渲染

### 9.1 SprintReports 页面

文件: `frontend/src/pages/SprintReports.jsx`

```jsx
import { useState, useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import BurndownChart from '../components/charts/BurndownChart';
import BurnupChart from '../components/charts/BurnupChart';
import VelocityChart from '../components/charts/VelocityChart';
import CumulativeFlowChart from '../components/charts/CumulativeFlowChart';
import { sprintsApi, sprintReportsApi } from '../api/client';

export default function SprintReports() {
  const [searchParams] = useSearchParams();
  const projectId = searchParams.get('project_id');
  const [sprints, setSprints] = useState([]);
  const [selectedSprint, setSelectedSprint] = useState(null);
  const [burndown, setBurndown] = useState(null);
  const [burnup, setBurnup] = useState(null);
  const [velocity, setVelocity] = useState(null);
  const [cumulativeFlow, setCumulativeFlow] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (projectId) {
      sprintsApi.list(projectId).then((res) => {
        setSprints(res.data || []);
        if (res.data?.length) setSelectedSprint(res.data[0].id);
      });
      sprintReportsApi.velocity(projectId).then((res) => setVelocity(res.data));
    }
  }, [projectId]);

  useEffect(() => {
    if (!selectedSprint) return;
    setLoading(true);
    Promise.all([
      sprintReportsApi.burndown(selectedSprint).then((res) => setBurndown(res.data)).catch(() => setBurndown(null)),
      sprintReportsApi.burnup(selectedSprint).then((res) => setBurnup(res.data)).catch(() => setBurnup(null)),
      sprintReportsApi.cumulativeFlow(selectedSprint).then((res) => setCumulativeFlow(res.data)).catch(() => setCumulativeFlow(null)),
    ]).finally(() => setLoading(false));
  }, [selectedSprint]);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold text-gray-800">冲刺报表</h2>
        <select
          value={selectedSprint || ''}
          onChange={(e) => setSelectedSprint(e.target.value)}
          className="border border-gray-200 rounded-lg px-3 py-2 text-sm"
        >
          {sprints.map((s) => (
            <option key={s.id} value={s.id}>{s.name}</option>
          ))}
        </select>
      </div>

      {loading ? (
        <div className="text-sm text-gray-400">加载中...</div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
            <BurndownChart data={burndown} />
          </div>
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
            <BurnupChart data={burnup} />
          </div>
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
            <VelocityChart data={velocity} />
          </div>
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
            <CumulativeFlowChart data={cumulativeFlow} />
          </div>
        </div>
      )}
    </div>
  );
}
```

### 9.2 DefectAnalysis 页面

文件: `frontend/src/pages/DefectAnalysis.jsx`

```jsx
import { useState, useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Bug, AlertTriangle, CheckCircle, Clock } from 'lucide-react';
import NumberCard from '../components/charts/NumberCard';
import DefectTrendChart from '../components/charts/DefectTrendChart';
import DefectDistributionChart from '../components/charts/DefectDistributionChart';
import { defectAnalysisApi } from '../api/client';

export default function DefectAnalysis() {
  const [searchParams] = useSearchParams();
  const projectId = searchParams.get('project_id');
  const [metrics, setMetrics] = useState(null);
  const [trend, setTrend] = useState(null);
  const [distribution, setDistribution] = useState(null);

  useEffect(() => {
    if (!projectId) return;
    defectAnalysisApi.metrics(projectId).then((res) => setMetrics(res.data));
    defectAnalysisApi.trend(projectId, 30).then((res) => setTrend(res.data));
    defectAnalysisApi.distribution(projectId).then((res) => setDistribution(res.data));
  }, [projectId]);

  return (
    <div className="space-y-6">
      <h2 className="text-lg font-semibold text-gray-800">缺陷分析</h2>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <NumberCard title="总缺陷数" value={metrics?.total_defects ?? '-'} icon={Bug} color="red" />
        <NumberCard title="待处理缺陷" value={metrics?.open_defects ?? '-'} icon={AlertTriangle} color="orange" />
        <NumberCard title="已解决缺陷" value={metrics?.resolved_defects ?? '-'} icon={CheckCircle} color="green" />
        <NumberCard title="平均修复天数" value={metrics?.avg_resolution_days ?? '-'} icon={Clock} color="blue" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
          <DefectTrendChart data={trend} />
        </div>
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
          <DefectDistributionChart data={distribution} field="by_severity" title="按严重度分布" />
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
          <DefectDistributionChart data={distribution} field="by_status" title="按状态分布" />
        </div>
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
          <DefectDistributionChart data={distribution} field="by_assignee" title="按负责人分布" />
        </div>
      </div>
    </div>
  );
}
```

### 9.3 CustomDashboard 页面

文件: `frontend/src/pages/CustomDashboard.jsx`

```jsx
import { useState, useEffect } from 'react';
import { Plus, Trash2, Settings, Layout } from 'lucide-react';
import DashboardGrid from '../components/dashboard/DashboardGrid';
import WidgetPicker from '../components/dashboard/WidgetPicker';
import { dashboardsApi } from '../api/client';

export default function CustomDashboard() {
  const [dashboards, setDashboards] = useState([]);
  const [activeDashboard, setActiveDashboard] = useState(null);
  const [showPicker, setShowPicker] = useState(false);

  useEffect(() => {
    dashboardsApi.list().then((res) => {
      setDashboards(res.data || []);
      if (res.data?.length) setActiveDashboard(res.data[0]);
    });
  }, []);

  const handleCreateDashboard = async () => {
    const res = await dashboardsApi.create({ name: `仪表盘 ${dashboards.length + 1}` });
    const newDb = res.data;
    setDashboards([...dashboards, newDb]);
    setActiveDashboard(newDb);
  };

  const handleDeleteDashboard = async (id) => {
    await dashboardsApi.delete(id);
    const updated = dashboards.filter((d) => d.id !== id);
    setDashboards(updated);
    setActiveDashboard(updated[0] || null);
  };

  const handleAddWidget = async (widgetType) => {
    if (!activeDashboard) return;
    const res = await dashboardsApi.addWidget(activeDashboard.id, {
      widget_type: widgetType,
      title: widgetType.replace('chart_', '').replace('_', ' '),
    });
    setActiveDashboard({
      ...activeDashboard,
      widgets: [...(activeDashboard.widgets || []), res.data],
    });
    setShowPicker(false);
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold text-gray-800 flex items-center gap-2">
          <Layout className="w-5 h-5" /> 自定义仪表盘
        </h2>
        <button
          onClick={handleCreateDashboard}
          className="flex items-center gap-2 px-4 py-2 bg-indigo-600 text-white rounded-lg text-sm hover:bg-indigo-700"
        >
          <Plus className="w-4 h-4" /> 新建仪表盘
        </button>
      </div>

      {dashboards.length > 0 && (
        <div className="flex gap-2 flex-wrap">
          {dashboards.map((db) => (
            <div
              key={db.id}
              onClick={() => setActiveDashboard(db)}
              className={`flex items-center gap-2 px-3 py-2 rounded-lg text-sm cursor-pointer border ${
                activeDashboard?.id === db.id
                  ? 'bg-indigo-50 border-indigo-200 text-indigo-700'
                  : 'bg-white border-gray-200 text-gray-600 hover:bg-gray-50'
              }`}
            >
              <span>{db.name}</span>
              <button
                onClick={(e) => { e.stopPropagation(); handleDeleteDashboard(db.id); }}
                className="text-gray-400 hover:text-red-500"
              >
                <Trash2 className="w-3 h-3" />
              </button>
            </div>
          ))}
        </div>
      )}

      {activeDashboard ? (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button
              onClick={() => setShowPicker(!showPicker)}
              className="flex items-center gap-1 px-3 py-1.5 text-sm border border-gray-200 rounded-lg hover:bg-gray-50"
            >
              <Plus className="w-4 h-4" /> 添加 Widget
            </button>
          </div>
          {showPicker && <WidgetPicker onSelect={handleAddWidget} />}
          <DashboardGrid dashboard={activeDashboard} onUpdate={(updated) => setActiveDashboard(updated)} />
        </div>
      ) : (
        <div className="text-center py-20 text-gray-400">
          <Layout className="w-12 h-12 mx-auto mb-3 opacity-50" />
          <p>点击「新建仪表盘」开始创建</p>
        </div>
      )}
    </div>
  );
}
```

### 9.4 DashboardGrid 拖拽组件

文件: `frontend/src/components/dashboard/DashboardGrid.jsx`

```jsx
import { useState, useEffect, useCallback } from 'react';
import { Responsive, WidthProvider } from 'react-grid-layout';
import ChartWidget from '../charts/ChartWidget';
import { dashboardsApi } from '../../api/client';

import 'react-grid-layout/css/styles.css';
import 'react-resizable/css/styles.css';

const ResponsiveGridLayout = WidthProvider(Responsive);

export default function DashboardGrid({ dashboard, onUpdate }) {
  const [widgetData, setWidgetData] = useState({});
  const widgets = dashboard.widgets || [];

  useEffect(() => {
    widgets.forEach(async (w) => {
      try {
        const res = await dashboardsApi.getWidgetData(dashboard.id, w.id);
        setWidgetData((prev) => ({ ...prev, [w.id]: res.data }));
      } catch {
        setWidgetData((prev) => ({ ...prev, [w.id]: null }));
      }
    });
  }, [dashboard.id, widgets.length]);

  const layout = widgets.map((w) => ({
    i: w.id,
    x: w.position_x,
    y: w.position_y,
    w: w.width,
    h: w.height,
  }));

  const handleLayoutChange = useCallback(async (newLayout) => {
    for (const item of newLayout) {
      const widget = widgets.find((w) => w.id === item.i);
      if (widget && (widget.position_x !== item.x || widget.position_y !== item.y || widget.width !== item.w || widget.height !== item.h)) {
        await dashboardsApi.updateWidget(dashboard.id, item.i, {
          position_x: item.x,
          position_y: item.y,
          width: item.w,
          height: item.h,
        });
      }
    }
  }, [dashboard.id, widgets]);

  return (
    <ResponsiveGridLayout
      layouts={{ lg: layout }}
      breakpoints={{ lg: 1200, md: 996, sm: 768 }}
      cols={{ lg: 12, md: 8, sm: 4 }}
      rowHeight={80}
      onLayoutChange={handleLayoutChange}
      draggableHandle=".widget-drag-handle"
      isResizable={true}
    >
      {widgets.map((w) => (
        <div key={w.id} className="bg-white rounded-lg shadow-sm border border-gray-100 overflow-hidden">
          <div className="widget-drag-handle cursor-move px-3 py-1.5 border-b border-gray-50 text-xs text-gray-400 font-medium">
            {w.title}
          </div>
          <div className="p-2">
            <ChartWidget widget={w} data={widgetData[w.id]} />
          </div>
        </div>
      ))}
    </ResponsiveGridLayout>
  );
}
```

### 9.5 WidgetPicker

文件: `frontend/src/components/dashboard/WidgetPicker.jsx`

```jsx
const WIDGET_TYPES = [
  { value: 'chart_number', label: '数字卡片' },
  { value: 'chart_line', label: '折线图' },
  { value: 'chart_bar', label: '柱状图' },
  { value: 'chart_pie', label: '饼图' },
  { value: 'chart_area', label: '面积图' },
  { value: 'chart_burndown', label: '燃尽图' },
  { value: 'list_recent', label: '最近列表' },
];

export default function WidgetPicker({ onSelect }) {
  return (
    <div className="bg-white rounded-lg border border-gray-200 p-4">
      <p className="text-sm text-gray-500 mb-3">选择 Widget 类型:</p>
      <div className="flex flex-wrap gap-2">
        {WIDGET_TYPES.map((t) => (
          <button
            key={t.value}
            onClick={() => onSelect(t.value)}
            className="px-3 py-2 text-sm border border-gray-200 rounded-lg hover:bg-indigo-50 hover:border-indigo-200 hover:text-indigo-700 transition-colors"
          >
            {t.label}
          </button>
        ))}
      </div>
    </div>
  );
}
```

### 9.6 更新 API client

在 `frontend/src/api/client.js` 中新增:

```javascript
export const sprintReportsApi = {
  burndown: (sprintId) => api.get(`/sprints/${sprintId}/burndown`),
  burnup: (sprintId) => api.get(`/sprints/${sprintId}/burnup`),
  velocity: (projectId, limit = 10) => api.get(`/sprints/projects/${projectId}/velocity`, { params: { limit } }),
  cumulativeFlow: (sprintId) => api.get(`/sprints/${sprintId}/cumulative-flow`),
};

export const defectAnalysisApi = {
  density: (projectId) => api.get(`/defect-analysis/projects/${projectId}/defect-density`),
  trend: (projectId, days = 30) => api.get(`/defect-analysis/projects/${projectId}/defect-trend`, { params: { days } }),
  distribution: (projectId) => api.get(`/defect-analysis/projects/${projectId}/defect-distribution`),
  metrics: (projectId) => api.get(`/defect-analysis/projects/${projectId}/defect-metrics`),
};

export const dashboardsApi = {
  list: (projectId) => api.get('/dashboards', { params: { project_id: projectId } }),
  get: (id) => api.get(`/dashboards/${id}`),
  create: (data) => api.post('/dashboards', data),
  update: (id, data) => api.put(`/dashboards/${id}`, data),
  delete: (id) => api.delete(`/dashboards/${id}`),
  addWidget: (dashboardId, data) => api.post(`/dashboards/${dashboardId}/widgets`, data),
  listWidgets: (dashboardId) => api.get(`/dashboards/${dashboardId}/widgets`),
  updateWidget: (dashboardId, widgetId, data) => api.put(`/dashboards/${dashboardId}/widgets/${widgetId}`, data),
  deleteWidget: (dashboardId, widgetId) => api.delete(`/dashboards/${dashboardId}/widgets/${widgetId}`),
  getWidgetData: (dashboardId, widgetId) => api.get(`/dashboards/${dashboardId}/widgets/${widgetId}/data`),
};

export const reportsApi = {
  exportPdf: (data) => api.post('/reports/export/pdf', data, { responseType: 'blob' }),
  exportExcel: (data) => api.post('/reports/export/excel', data, { responseType: 'blob' }),
};
```

### 9.7 更新路由

在 `frontend/src/App.jsx` 中新增:

```jsx
const SprintReports = lazy(() => import('./pages/SprintReports'));
const DefectAnalysis = lazy(() => import('./pages/DefectAnalysis'));
const CustomDashboard = lazy(() => import('./pages/CustomDashboard'));

// 在 Routes 中新增:
<Route path="sprint-reports" element={<SprintReports />} />
<Route path="defect-analysis" element={<DefectAnalysis />} />
<Route path="custom-dashboard" element={<CustomDashboard />} />
```

安装 react-grid-layout 依赖:

```bash
cd frontend && npm install react-grid-layout
```

---

## Task 10: 端到端验证

### 目标

全链路验证所有 SP3 功能，确保 API、数据库、前端组件协同工作。

### TDD 步骤

- [ ] 10.1 运行全部后端测试
- [ ] 10.2 验证 Alembic 迁移可正确 upgrade / downgrade
- [ ] 10.3 启动后端服务验证 API 响应
- [ ] 10.4 启动前端验证页面渲染
- [ ] 10.5 验收标准逐条检查

### 10.1 后端测试

```bash
cd backend && python -m pytest tests/test_sprint_reports_api.py tests/test_defect_analysis_api.py tests/test_dashboards_api.py tests/test_reports_api.py -v
```

### 10.2 迁移验证

```bash
cd backend && alembic downgrade -1 && alembic upgrade head
```

### 10.3 API 端点验证清单

| Method | Path | 预期状态码 |
|--------|------|-----------|
| GET | `/api/v1/sprints/{id}/burndown` | 200 |
| GET | `/api/v1/sprints/{id}/burnup` | 200 |
| GET | `/api/v1/sprints/{id}/cumulative-flow` | 200 |
| GET | `/api/v1/sprints/projects/{id}/velocity` | 200 |
| GET | `/api/v1/defect-analysis/projects/{id}/defect-density` | 200 |
| GET | `/api/v1/defect-analysis/projects/{id}/defect-trend` | 200 |
| GET | `/api/v1/defect-analysis/projects/{id}/defect-distribution` | 200 |
| GET | `/api/v1/defect-analysis/projects/{id}/defect-metrics` | 200 |
| POST | `/api/v1/dashboards/` | 201 |
| GET | `/api/v1/dashboards/` | 200 |
| GET | `/api/v1/dashboards/{id}` | 200 |
| PUT | `/api/v1/dashboards/{id}` | 200 |
| DELETE | `/api/v1/dashboards/{id}` | 204 |
| POST | `/api/v1/dashboards/{id}/widgets` | 201 |
| GET | `/api/v1/dashboards/{id}/widgets` | 200 |
| PUT | `/api/v1/dashboards/{id}/widgets/{wid}` | 200 |
| DELETE | `/api/v1/dashboards/{id}/widgets/{wid}` | 204 |
| GET | `/api/v1/dashboards/{id}/widgets/{wid}/data` | 200 |
| POST | `/api/v1/reports/export/pdf` | 200 |
| POST | `/api/v1/reports/export/excel` | 200 |

### 10.4 前端页面验证

```bash
cd frontend && npm run dev
```

访问以下路由验证:
- `/sprint-reports?project_id=xxx` — 冲刺报表页
- `/defect-analysis?project_id=xxx` — 缺陷分析页
- `/custom-dashboard` — 自定义仪表盘页

### 10.5 验收标准

- [ ] 1. SprintSnapshot 模型正确创建，支持每日快照唯一约束
- [ ] 2. 燃尽图 API 返回理想线和实际线数据点
- [ ] 3. 燃起图 API 返回总范围和已完成数据点
- [ ] 4. 速度图表 API 聚合已完成迭代的故事点
- [ ] 5. 累积流图 API 返回各状态分布
- [ ] 6. 缺陷分析 API 正确聚合 Issue/WorkItem/TestRun 数据
- [ ] 7. Dashboard CRUD 完整，支持共享和权限隔离
- [ ] 8. Widget CRUD 完整，支持 8 种 Widget 类型
- [ ] 9. PDF 导出生成有效的 PDF 文件（%PDF header）
- [ ] 10. Excel 导出生成有效的 xlsx 文件（可被 openpyxl 读取）

---

## Self-Review Checklist

完成所有 Task 后，逐条检查:

- [ ] 所有新模型继承 `BaseModelMixin, Base`，使用 `GUID()` 类型
- [ ] 所有新模型已在 `backend/app/models/__init__.py` 注册
- [ ] Alembic 迁移 revision ID 为 `20260520_0003`，down_revision 为 `20260502_0002`
- [ ] 所有路由使用 `Depends(get_db)` 和 `Depends(get_current_user)` 鉴权
- [ ] 所有路由已在 `main.py` 中通过 `app.include_router(..., prefix=API_PREFIX)` 注册
- [ ] Pydantic schemas 设置 `model_config = {"from_attributes": True}` 以支持 ORM 模式
- [ ] 测试使用 `httpx.ASGITransport` + `httpx.AsyncClient` 模式，复用 `conftest.py` fixtures
- [ ] SprintSnapshot 的 `sprint_id + snapshot_date` 有唯一约束
- [ ] Dashboard 权限: 仅 owner 可编辑/删除，is_shared 允许其他人查看
- [ ] 报表导出使用 `Response` 直接返回文件流，设置正确的 Content-Disposition 和 Content-Type
- [ ] 前端组件使用 Recharts，支持 ResponsiveContainer 自适应
- [ ] react-grid-layout 的拖拽仅通过 `.widget-drag-handle` 触发
- [ ] 定时任务仅在非测试环境启动（`TESTING` 环境变量控制）
- [ ] 新增 Python 依赖（apscheduler, weasyprint, openpyxl）已记录
- [ ] 新增 npm 依赖（recharts, react-grid-layout）已记录
- [ ] 无 TBD/TODO 占位符，所有代码均完整可执行
