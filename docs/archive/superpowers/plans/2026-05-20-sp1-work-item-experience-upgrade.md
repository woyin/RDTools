# SP1: 工作项体验升级 — 实施计划

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 RDTools 工作项管理从"基本可用"提升到对标 JIRA/禅道的企业级水准，为后续 AI/报表/集成子项目奠定数据基础。

**Architecture:** 在现有 domain-module 架构上扩展。后端新增 3 个模型文件 + 3 个域模块，扩展 WorkItem 模型。前端新增组件和视图切换。

**Tech Stack:** FastAPI + SQLAlchemy async + Pydantic (后端), React 19 + Tailwind CSS 4 + @hello-pangea/dnd (前端)

**Spec:** `docs/superpowers/specs/2026-05-20-rdtools-enterprise-benchmark-design.md`

**Already exists in codebase:** WorkItem 已有 `parent_id`, `due_date`, `children` relationship, `parent` relationship。子任务基础架构部分完成。

---

## File Structure

### Backend — 新增文件

```
backend/app/models/custom_field.py      # CustomField, CustomFieldValue 模型
backend/app/models/saved_filter.py      # SavedFilter 模型
backend/app/models/time_log.py          # TimeLog 模型
backend/app/custom_fields/              # 自定义字段域模块
    __init__.py
    router.py
    schemas.py
    service.py
backend/app/filters/                    # 高级搜索与筛选域模块
    __init__.py
    router.py
    schemas.py
    service.py                          # SearchService (条件→SQLAlchemy查询)
backend/app/time_logs/                  # 工时追踪域模块
    __init__.py
    router.py
    schemas.py
backend/tests/test_custom_fields_api.py
backend/tests/test_filters_api.py
backend/tests/test_time_logs_api.py
backend/tests/test_bulk_operations_api.py
```

### Backend — 修改文件

```
backend/app/models/__init__.py          # 注册新模型
backend/app/models/work_item.py         # 新增 start_date, original_estimate, remaining_estimate, completion_percentage
backend/app/work_items/schemas.py       # WorkItemCreate/Update/Response 新增字段, custom_fields 支持
backend/app/work_items/router.py        # 新增 /search, /bulk, /{id}/children, /{id}/tree 端点
backend/app/main.py                     # 注册新路由
backend/alembic/versions/20260520_0003_sp1.py  # 数据库迁移
```

### Frontend — 新增文件

```
frontend/src/components/KanbanBoard.jsx     # 看板组件
frontend/src/components/GanttChart.jsx      # 甘特图组件
frontend/src/components/FilterBar.jsx       # 高级筛选器组件
frontend/src/components/TimeLogPanel.jsx    # 工时记录面板
```

### Frontend — 修改文件

```
frontend/src/api/client.js              # 新增 customFieldsApi, filtersApi, timeLogsApi
frontend/src/pages/WorkItems.jsx         # 新增视图切换(列表/看板/甘特图), 筛选器, 批量操作
```

---

### Task 1: CustomField 和 CustomFieldValue 模型

**Files:**
- Create: `backend/app/models/custom_field.py`
- Modify: `backend/app/models/__init__.py`

- [ ] **Step 1: 编写模型文件**

```python
# backend/app/models/custom_field.py
"""Custom field definitions and values for work items."""

from __future__ import annotations

import enum
import uuid
from datetime import date

from sqlalchemy import Date, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class CustomFieldType(str, enum.Enum):
    text = "text"
    number = "number"
    date = "date"
    select = "select"
    multi_select = "multi_select"
    user = "user"
    url = "url"


class CustomField(BaseModelMixin, Base):
    __tablename__ = "custom_fields"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    field_key: Mapped[str] = mapped_column(String(100), nullable=False)
    field_type: Mapped[str] = mapped_column(String(50), nullable=False)
    options: Mapped[dict | None] = mapped_column(Text, nullable=True)  # JSON string
    required: Mapped[bool] = mapped_column(default=False)
    default_value: Mapped[str | None] = mapped_column(String(500), nullable=True)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    values: Mapped[list["CustomFieldValue"]] = relationship(
        back_populates="field", lazy="selectin", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("project_id", "field_key", name="uq_custom_field_project_key"),
    )


class CustomFieldValue(BaseModelMixin, Base):
    __tablename__ = "custom_field_values"

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("custom_fields.id", ondelete="CASCADE"), nullable=False, index=True
    )
    value_text: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    value_number: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    value_json: Mapped[dict | None] = mapped_column(Text, nullable=True)  # JSON string

    field: Mapped["CustomField"] = relationship(back_populates="values", lazy="selectin")

    __table_args__ = (
        UniqueConstraint("work_item_id", "field_id", name="uq_field_value_item_field"),
    )
```

- [ ] **Step 2: 在 `__init__.py` 中注册模型**

在 `backend/app/models/__init__.py` 添加:
```python
from app.models.custom_field import CustomField, CustomFieldType, CustomFieldValue
```

并在 `__all__` 列表中添加 `"CustomField"`, `"CustomFieldType"`, `"CustomFieldValue"`。

- [ ] **Step 3: 验证模型可导入**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -c "from app.models import CustomField, CustomFieldValue; print('OK')"`
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add backend/app/models/custom_field.py backend/app/models/__init__.py
git commit -m "feat(sp1): add CustomField and CustomFieldValue models"
```

---

### Task 2: SavedFilter 和 TimeLog 模型

**Files:**
- Create: `backend/app/models/saved_filter.py`
- Create: `backend/app/models/time_log.py`
- Modify: `backend/app/models/__init__.py`
- Modify: `backend/app/models/work_item.py`

- [ ] **Step 1: 编写 SavedFilter 模型**

```python
# backend/app/models/saved_filter.py
"""Saved search filter definitions."""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class SavedFilter(BaseModelMixin, Base):
    __tablename__ = "saved_filters"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    is_shared: Mapped[bool] = mapped_column(Boolean, default=False)
    conditions: Mapped[dict] = mapped_column(Text, nullable=False)  # JSON string
    sort: Mapped[dict | None] = mapped_column(Text, nullable=True)  # JSON string
```

- [ ] **Step 2: 编写 TimeLog 模型**

```python
# backend/app/models/time_log.py
"""Time tracking logs for work items."""

from __future__ import annotations

import enum
import uuid
from datetime import date

from sqlalchemy import Date, Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class ActivityType(str, enum.Enum):
    development = "development"
    testing = "testing"
    review = "review"
    meeting = "meeting"
    other = "other"


class TimeLog(BaseModelMixin, Base):
    __tablename__ = "time_logs"

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    hours: Mapped[float] = mapped_column(Float, nullable=False)
    logged_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    activity_type: Mapped[str] = mapped_column(
        String(50), default=ActivityType.development.value
    )
```

- [ ] **Step 3: 扩展 WorkItem 模型**

在 `backend/app/models/work_item.py` 的 `WorkItem` 类中，在 `due_date` 字段之后、`source_summary` 之前，添加:

```python
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    original_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    remaining_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    completion_percentage: Mapped[float] = mapped_column(Float, default=0.0)
```

同时在文件顶部 import 区确认已有 `from datetime import date`。

- [ ] **Step 4: 在 `__init__.py` 中注册新模型**

添加:
```python
from app.models.saved_filter import SavedFilter
from app.models.time_log import ActivityType, TimeLog
```

在 `__all__` 列表中添加: `"SavedFilter"`, `"TimeLog"`, `"ActivityType"`。

- [ ] **Step 5: 验证所有模型可导入**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -c "from app.models import CustomField, CustomFieldValue, SavedFilter, TimeLog, ActivityType; print('OK')"`
Expected: `OK`

- [ ] **Step 6: Commit**

```bash
git add backend/app/models/saved_filter.py backend/app/models/time_log.py backend/app/models/work_item.py backend/app/models/__init__.py
git commit -m "feat(sp1): add SavedFilter, TimeLog models and extend WorkItem fields"
```

---

### Task 3: 数据库迁移

**Files:**
- Create: `backend/alembic/versions/20260520_0003_sp1_work_item_upgrade.py`

- [ ] **Step 1: 编写迁移文件**

```python
# backend/alembic/versions/20260520_0003_sp1_work_item_upgrade.py
"""SP1 work item upgrade: custom fields, saved filters, time logs, work item extensions.

Revision ID: 0003_sp1
Revises: 0002_productization
Create Date: 2026-05-20
"""

from alembic import op
import sqlalchemy as sa

revision = "0003_sp1"
down_revision = "0002_productization"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Custom fields
    op.create_table(
        "custom_fields",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("field_key", sa.String(100), nullable=False),
        sa.Column("field_type", sa.String(50), nullable=False),
        sa.Column("options", sa.Text, nullable=True),
        sa.Column("required", sa.Boolean, default=False),
        sa.Column("default_value", sa.String(500), nullable=True),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("sort_order", sa.Integer, default=0),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("project_id", "field_key", name="uq_custom_field_project_key"),
    )

    op.create_table(
        "custom_field_values",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("work_item_id", sa.String(32), sa.ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("field_id", sa.String(32), sa.ForeignKey("custom_fields.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("value_text", sa.String(2000), nullable=True),
        sa.Column("value_number", sa.Float, nullable=True),
        sa.Column("value_date", sa.Date, nullable=True),
        sa.Column("value_json", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("work_item_id", "field_id", name="uq_field_value_item_field"),
    )

    # Saved filters
    op.create_table(
        "saved_filters",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("owner_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=True, index=True),
        sa.Column("is_shared", sa.Boolean, default=False),
        sa.Column("conditions", sa.Text, nullable=False),
        sa.Column("sort", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )

    # Time logs
    op.create_table(
        "time_logs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("work_item_id", sa.String(32), sa.ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("hours", sa.Float, nullable=False),
        sa.Column("logged_date", sa.Date, nullable=False, index=True),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("activity_type", sa.String(50), default="development"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )

    # WorkItem new columns
    op.add_column("work_items", sa.Column("start_date", sa.Date, nullable=True))
    op.add_column("work_items", sa.Column("original_estimate", sa.Float, nullable=True))
    op.add_column("work_items", sa.Column("remaining_estimate", sa.Float, nullable=True))
    op.add_column("work_items", sa.Column("completion_percentage", sa.Float, server_default="0.0"))


def downgrade() -> None:
    op.drop_column("work_items", "completion_percentage")
    op.drop_column("work_items", "remaining_estimate")
    op.drop_column("work_items", "original_estimate")
    op.drop_column("work_items", "start_date")
    op.drop_table("time_logs")
    op.drop_table("saved_filters")
    op.drop_table("custom_field_values")
    op.drop_table("custom_fields")
```

- [ ] **Step 2: 验证迁移可执行**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m alembic upgrade head`
Expected: 无报错

- [ ] **Step 3: Commit**

```bash
git add backend/alembic/versions/20260520_0003_sp1_work_item_upgrade.py
git commit -m "feat(sp1): add database migration for custom fields, filters, time logs"
```

---

### Task 4: 自定义字段 API

**Files:**
- Create: `backend/app/custom_fields/__init__.py`
- Create: `backend/app/custom_fields/schemas.py`
- Create: `backend/app/custom_fields/router.py`
- Create: `backend/app/custom_fields/service.py`
- Create: `backend/tests/test_custom_fields_api.py`
- Modify: `backend/app/main.py`

- [ ] **Step 1: 编写 schemas**

```python
# backend/app/custom_fields/schemas.py
"""Custom field API schemas."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.models.custom_field import CustomFieldType


class CustomFieldCreate(BaseModel):
    name: str
    field_key: str
    field_type: CustomFieldType
    options: dict[str, list[str]] | None = None  # {"choices": ["A", "B", "C"]}
    required: bool = False
    default_value: str | None = None
    description: str | None = None
    sort_order: int = 0


class CustomFieldUpdate(BaseModel):
    name: str | None = None
    options: dict[str, list[str]] | None = None
    required: bool | None = None
    default_value: str | None = None
    description: str | None = None
    sort_order: int | None = None


class CustomFieldResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    field_key: str
    field_type: CustomFieldType
    options: dict | None = None
    required: bool
    default_value: str | None = None
    description: str | None = None
    sort_order: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
```

- [ ] **Step 2: 编写 service**

```python
# backend/app/custom_fields/service.py
"""Custom field business logic."""

import json
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.custom_field import CustomField, CustomFieldValue


async def validate_field_value(
    db: AsyncSession, field: CustomField, value: dict
) -> None:
    """Validate a custom field value against its type and options."""
    field_type = field.field_type
    raw = value.get("value")

    if field.required and (raw is None or raw == ""):
        raise ValueError(f"自定义字段 '{field.name}' 为必填项")

    if raw is None:
        return

    if field_type == "number":
        try:
            float(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"自定义字段 '{field.name}' 必须为数字") from exc

    if field_type in ("select", "multi_select") and field.options:
        opts = json.loads(field.options) if isinstance(field.options, str) else field.options
        choices = opts.get("choices", [])
        if field_type == "select" and str(raw) not in choices:
            raise ValueError(f"自定义字段 '{field.name}' 值 '{raw}' 不在选项中")
        if field_type == "multi_select":
            if isinstance(raw, list):
                for v in raw:
                    if str(v) not in choices:
                        raise ValueError(f"自定义字段 '{field.name}' 值 '{v}' 不在选项中")


async def save_custom_field_values(
    db: AsyncSession,
    work_item_id: uuid.UUID,
    project_id: uuid.UUID,
    custom_fields: dict[str, Any] | None,
) -> None:
    """Save custom field values for a work item."""
    if not custom_fields:
        return

    # Load field definitions for the project
    result = await db.execute(
        select(CustomField).where(CustomField.project_id == project_id)
    )
    fields = {f.field_key: f for f in result.scalars().all()}

    for key, value in custom_fields.items():
        field = fields.get(key)
        if not field:
            continue

        # Validate
        raw = value if not isinstance(value, dict) else value.get("value", value)
        await validate_field_value(db, field, {"value": raw})

        # Upsert value
        existing = await db.execute(
            select(CustomFieldValue).where(
                CustomFieldValue.work_item_id == work_item_id,
                CustomFieldValue.field_id == field.id,
            )
        )
        existing_val = existing.scalar_one_or_none()

        value_data = _encode_value(field.field_type, raw)

        if existing_val:
            for k, v in value_data.items():
                setattr(existing_val, k, v)
        else:
            fv = CustomFieldValue(
                work_item_id=work_item_id,
                field_id=field.id,
                **value_data,
            )
            db.add(fv)


async def load_custom_field_values(
    db: AsyncSession, work_item_id: uuid.UUID
) -> dict[str, Any]:
    """Load custom field values for a work item as {field_key: value}."""
    result = await db.execute(
        select(CustomFieldValue).where(
            CustomFieldValue.work_item_id == work_item_id
        )
    )
    values = result.scalars().all()

    out: dict[str, Any] = {}
    for fv in values:
        if fv.field and fv.field.field_key:
            out[fv.field.field_key] = _decode_value(fv)
    return out


def _encode_value(field_type: str, raw: Any) -> dict:
    """Encode a raw value into the appropriate column(s)."""
    if field_type in ("text", "select", "url", "user"):
        return {"value_text": str(raw) if raw is not None else None}
    if field_type == "number":
        return {"value_number": float(raw) if raw is not None else None}
    if field_type == "date":
        return {"value_date": raw}
    if field_type == "multi_select":
        return {"value_json": json.dumps(raw) if raw is not None else None}
    return {"value_text": str(raw) if raw is not None else None}


def _decode_value(fv: CustomFieldValue) -> Any:
    """Decode a CustomFieldValue into a Python value."""
    if fv.value_text is not None:
        return fv.value_text
    if fv.value_number is not None:
        return fv.value_number
    if fv.value_date is not None:
        return str(fv.value_date)
    if fv.value_json is not None:
        return json.loads(fv.value_json)
    return None
```

- [ ] **Step 3: 编写 router**

```python
# backend/app/custom_fields/router.py
"""Custom field CRUD router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.custom_field import CustomField
from app.models.user import User
from app.custom_fields.schemas import (
    CustomFieldCreate,
    CustomFieldResponse,
    CustomFieldUpdate,
)

router = APIRouter(prefix="/projects/{project_id}/custom-fields", tags=["自定义字段"])


@router.get("/", response_model=list[CustomFieldResponse])
async def list_custom_fields(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(CustomField)
        .where(CustomField.project_id == project_id)
        .order_by(CustomField.sort_order)
    )
    return result.scalars().all()


@router.post("/", response_model=CustomFieldResponse, status_code=status.HTTP_201_CREATED)
async def create_custom_field(
    project_id: uuid.UUID,
    data: CustomFieldCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    import json
    field = CustomField(
        project_id=project_id,
        name=data.name,
        field_key=data.field_key,
        field_type=data.field_type.value,
        options=json.dumps(data.options) if data.options else None,
        required=data.required,
        default_value=data.default_value,
        description=data.description,
        sort_order=data.sort_order,
    )
    db.add(field)
    await db.flush()
    await db.refresh(field)
    return field


@router.put("/{field_id}", response_model=CustomFieldResponse)
async def update_custom_field(
    project_id: uuid.UUID,
    field_id: uuid.UUID,
    data: CustomFieldUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    import json
    result = await db.execute(
        select(CustomField).where(
            CustomField.id == field_id, CustomField.project_id == project_id
        )
    )
    field = result.scalar_one_or_none()
    if not field:
        raise HTTPException(status_code=404, detail="自定义字段不存在")
    update_data = data.model_dump(exclude_unset=True)
    if "options" in update_data and update_data["options"] is not None:
        update_data["options"] = json.dumps(update_data["options"])
    for k, v in update_data.items():
        setattr(field, k, v)
    await db.flush()
    await db.refresh(field)
    return field


@router.delete("/{field_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_custom_field(
    project_id: uuid.UUID,
    field_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(CustomField).where(
            CustomField.id == field_id, CustomField.project_id == project_id
        )
    )
    field = result.scalar_one_or_none()
    if not field:
        raise HTTPException(status_code=404, detail="自定义字段不存在")
    await db.delete(field)
    await db.flush()
```

- [ ] **Step 4: 创建 `__init__.py`**

```python
# backend/app/custom_fields/__init__.py
```

- [ ] **Step 5: 注册路由到 main.py**

在 `backend/app/main.py` 中添加 import 和注册:

```python
from app.custom_fields.router import router as custom_fields_router
# ... 在其他 router 注册附近:
app.include_router(custom_fields_router, prefix=API_PREFIX)
```

- [ ] **Step 6: 编写测试**

```python
# backend/tests/test_custom_fields_api.py
"""Custom fields API tests."""

import json
import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_custom_field_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create
        r = await c.post(f"/api/v1/projects/{pid}/custom-fields", json={
            "name": "紧急程度", "field_key": "urgency",
            "field_type": "select",
            "options": {"choices": ["普通", "紧急", "特急"]},
            "required": True,
        })
        assert r.status_code == 201
        fid = r.json()["id"]
        assert r.json()["name"] == "紧急程度"

        # List
        r = await c.get(f"/api/v1/projects/{pid}/custom-fields")
        assert r.status_code == 200
        assert len(r.json()) == 1

        # Update
        r = await c.put(f"/api/v1/projects/{pid}/custom-fields/{fid}", json={
            "required": False,
        })
        assert r.status_code == 200
        assert r.json()["required"] is False

        # Delete
        r = await c.delete(f"/api/v1/projects/{pid}/custom-fields/{fid}")
        assert r.status_code == 204

        # Verify deleted
        r = await c.get(f"/api/v1/projects/{pid}/custom-fields")
        assert len(r.json()) == 0


@pytest.mark.asyncio
async def test_custom_field_duplicate_key(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(f"/api/v1/projects/{pid}/custom-fields", json={
            "name": "A", "field_key": "dup_key", "field_type": "text",
        })
        assert r.status_code == 201
        r = await c.post(f"/api/v1/projects/{pid}/custom-fields", json={
            "name": "B", "field_key": "dup_key", "field_type": "text",
        })
        assert r.status_code in (400, 409, 500)  # uniqueness violation
```

- [ ] **Step 7: 运行测试验证**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_custom_fields_api.py -v`
Expected: 2 passed

- [ ] **Step 8: Commit**

```bash
git add backend/app/custom_fields/ backend/tests/test_custom_fields_api.py backend/app/main.py
git commit -m "feat(sp1): add custom field CRUD API with tests"
```

---

### Task 5: 高级搜索 API

**Files:**
- Create: `backend/app/filters/__init__.py`
- Create: `backend/app/filters/schemas.py`
- Create: `backend/app/filters/service.py`
- Create: `backend/app/filters/router.py`
- Create: `backend/tests/test_filters_api.py`
- Modify: `backend/app/main.py`

- [ ] **Step 1: 编写 schemas**

```python
# backend/app/filters/schemas.py
"""Filter and search API schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class FilterCondition(BaseModel):
    field: str
    op: str  # eq, neq, in, not_in, gt, gte, lt, lte, between, contains, is_empty, is_not_empty
    value: object = None


class FilterGroup(BaseModel):
    operator: str = "AND"  # AND | OR
    conditions: list[FilterCondition | "FilterGroup"]


class SearchRequest(BaseModel):
    project_id: uuid.UUID | None = None
    portfolio_id: uuid.UUID | None = None
    filters: FilterGroup
    page: int = 1
    page_size: int = 50


class SearchResponse(BaseModel):
    items: list[dict]
    total: int
    page: int
    page_size: int


class SavedFilterCreate(BaseModel):
    name: str
    project_id: uuid.UUID | None = None
    is_shared: bool = False
    conditions: FilterGroup
    sort: dict | None = None


class SavedFilterUpdate(BaseModel):
    name: str | None = None
    is_shared: bool | None = None
    conditions: FilterGroup | None = None
    sort: dict | None = None


class SavedFilterResponse(BaseModel):
    id: uuid.UUID
    name: str
    owner_id: uuid.UUID
    project_id: uuid.UUID | None = None
    is_shared: bool
    conditions: dict
    sort: dict | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
```

- [ ] **Step 2: 编写 SearchService**

```python
# backend/app/filters/service.py
"""Search service: converts filter conditions to SQLAlchemy queries."""

import json
from datetime import date, datetime

from sqlalchemy import and_, or_, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_item import WorkItem
from app.models.custom_field import CustomField, CustomFieldValue


# Map of filterable WorkItem columns
_WORK_ITEM_FIELDS = {
    "status": WorkItem.status,
    "type": WorkItem.type,
    "priority": WorkItem.priority,
    "title": WorkItem.title,
    "owner_id": WorkItem.owner_id,
    "reporter_id": WorkItem.reporter_id,
    "project_id": WorkItem.project_id,
    "portfolio_id": WorkItem.portfolio_id,
    "team_id": WorkItem.team_id,
    "parent_id": WorkItem.parent_id,
    "created_at": WorkItem.created_at,
    "updated_at": WorkItem.updated_at,
    "due_date": WorkItem.due_date,
    "start_date": WorkItem.start_date,
}


def _resolve_special_value(value: str):
    """Resolve special dynamic values."""
    from app.core.deps import _get_current_user_static  # noqa
    # Special values are resolved at query time
    return value


def _build_condition(cond: dict):
    """Build a single SQLAlchemy filter expression."""
    field_name = cond["field"]
    op = cond["op"]
    value = cond.get("value")

    # Custom field
    if field_name.startswith("custom:"):
        field_key = field_name[7:]
        return _build_custom_field_condition(field_key, op, value)

    # Standard field
    col = _WORK_ITEM_FIELDS.get(field_name)
    if col is None:
        raise ValueError(f"未知字段: {field_name}")

    if op == "eq":
        return col == value
    if op == "neq":
        return col != value
    if op == "in":
        return col.in_(value if isinstance(value, list) else [value])
    if op == "not_in":
        return ~col.in_(value if isinstance(value, list) else [value])
    if op == "gt":
        return col > value
    if op == "gte":
        return col >= value
    if op == "lt":
        return col < value
    if op == "lte":
        return col <= value
    if op == "between":
        vals = value if isinstance(value, list) else [value, value]
        return col.between(vals[0], vals[1])
    if op == "contains":
        return col.contains(value)
    if op == "is_empty":
        return col.is_(None)
    if op == "is_not_empty":
        return col.isnot(None)

    raise ValueError(f"未知操作符: {op}")


def _build_custom_field_condition(field_key: str, op: str, value):
    """Build a subquery condition for custom field values."""
    sq = (
        select(CustomFieldValue.work_item_id)
        .join(CustomField, CustomFieldValue.field_id == CustomField.id)
        .where(CustomField.field_key == field_key)
    )
    if op == "eq":
        sq = sq.where(CustomFieldValue.value_text == str(value))
    elif op == "contains":
        sq = sq.where(CustomFieldValue.value_text.contains(str(value)))
    elif op == "is_empty":
        sq = sq.where(CustomFieldValue.value_text.is_(None))
    else:
        sq = sq.where(CustomFieldValue.value_text == str(value))
    return WorkItem.id.in_(sq)


def build_filter_expression(filter_group: dict):
    """Convert a FilterGroup dict into a SQLAlchemy expression."""
    operator = filter_group.get("operator", "AND")
    conditions = filter_group.get("conditions", [])

    expressions = []
    for cond in conditions:
        if "conditions" in cond:
            # Nested group
            expressions.append(build_filter_expression(cond))
        else:
            expressions.append(_build_condition(cond))

    if not expressions:
        return True

    if operator == "OR":
        return or_(*expressions)
    return and_(*expressions)


async def execute_search(
    db: AsyncSession, filter_group: dict,
    project_id=None, portfolio_id=None,
    page: int = 1, page_size: int = 50,
) -> tuple[list, int]:
    """Execute a search and return (items, total_count)."""
    query = select(WorkItem)

    if project_id:
        query = query.where(WorkItem.project_id == project_id)
    if portfolio_id:
        query = query.where(WorkItem.portfolio_id == portfolio_id)

    expr = build_filter_expression(filter_group)
    query = query.where(expr)

    # Count
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar() or 0

    # Paginate
    query = query.order_by(WorkItem.created_at.desc())
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    items = result.scalars().all()

    return items, total
```

- [ ] **Step 3: 编写 filter router**

```python
# backend/app/filters/router.py
"""Filter and search router."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.saved_filter import SavedFilter
from app.models.user import User
from app.work_items.schemas import WorkItemResponse
from app.filters.schemas import (
    SavedFilterCreate,
    SavedFilterResponse,
    SavedFilterUpdate,
    SearchRequest,
    SearchResponse,
)
from app.filters.service import execute_search

router = APIRouter(prefix="/filters", tags=["筛选器"])


@router.post("/search", response_model=SearchResponse)
async def search_work_items(
    data: SearchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items, total = await execute_search(
        db,
        data.filters.model_dump(),
        project_id=data.project_id,
        portfolio_id=data.portfolio_id,
        page=data.page,
        page_size=data.page_size,
    )
    return SearchResponse(
        items=[WorkItemResponse.model_validate(wi).model_dump() for wi in items],
        total=total,
        page=data.page,
        page_size=data.page_size,
    )


@router.post("/", response_model=SavedFilterResponse, status_code=status.HTTP_201_CREATED)
async def create_saved_filter(
    data: SavedFilterCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sf = SavedFilter(
        name=data.name,
        owner_id=current_user.id,
        project_id=data.project_id,
        is_shared=data.is_shared,
        conditions=json.dumps(data.conditions.model_dump()),
        sort=json.dumps(data.sort) if data.sort else None,
    )
    db.add(sf)
    await db.flush()
    await db.refresh(sf)
    return sf


@router.get("/", response_model=list[SavedFilterResponse])
async def list_saved_filters(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(SavedFilter).where(
            (SavedFilter.owner_id == current_user.id) | (SavedFilter.is_shared == True)
        )
    )
    return result.scalars().all()


@router.delete("/{filter_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_filter(
    filter_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(SavedFilter).where(SavedFilter.id == filter_id)
    )
    sf = result.scalar_one_or_none()
    if not sf:
        raise HTTPException(status_code=404, detail="筛选器不存在")
    if sf.owner_id != current_user.id:
        raise HTTPException(status_code=403, detail="无权删除")
    await db.delete(sf)
    await db.flush()
```

- [ ] **Step 4: 创建 `__init__.py`，注册路由到 main.py**

```python
# backend/app/filters/__init__.py
```

在 `backend/app/main.py` 添加:
```python
from app.filters.router import router as filters_router
app.include_router(filters_router, prefix=API_PREFIX)
```

- [ ] **Step 5: 编写测试**

```python
# backend/tests/test_filters_api.py
"""Filters and search API tests."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_search_by_status(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        await c.post("/api/v1/work-items/", json={"title": "A", "project_id": pid, "status": "in_progress"})
        await c.post("/api/v1/work-items/", json={"title": "B", "project_id": pid, "status": "needs_triage"})

        r = await c.post("/api/v1/filters/search", json={
            "project_id": pid,
            "filters": {"operator": "AND", "conditions": [
                {"field": "status", "op": "eq", "value": "in_progress"}
            ]},
        })
        assert r.status_code == 200
        assert len(r.json()["items"]) == 1
        assert r.json()["items"][0]["title"] == "A"


@pytest.mark.asyncio
async def test_saved_filter_crud(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/filters/", json={
            "name": "我的待办",
            "conditions": {"operator": "AND", "conditions": [
                {"field": "status", "op": "in", "value": ["needs_triage", "in_progress"]}
            ]},
        })
        assert r.status_code == 201
        fid = r.json()["id"]

        r = await c.get("/api/v1/filters/")
        assert r.status_code == 200
        assert any(f["id"] == fid for f in r.json())

        r = await c.delete(f"/api/v1/filters/{fid}")
        assert r.status_code == 204
```

- [ ] **Step 6: 运行测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_filters_api.py -v`
Expected: 2 passed

- [ ] **Step 7: Commit**

```bash
git add backend/app/filters/ backend/tests/test_filters_api.py backend/app/main.py
git commit -m "feat(sp1): add advanced search and saved filters API"
```

---

### Task 6: 工时追踪 API

**Files:**
- Create: `backend/app/time_logs/__init__.py`
- Create: `backend/app/time_logs/schemas.py`
- Create: `backend/app/time_logs/router.py`
- Create: `backend/tests/test_time_logs_api.py`
- Modify: `backend/app/main.py`

按照 Task 4 和 Task 5 的相同模式:
- Schemas: `TimeLogCreate`, `TimeLogResponse`
- Router: `POST /work-items/{id}/time-logs`, `GET /work-items/{id}/time-logs`, `DELETE /work-items/{id}/time-logs/{log_id}`, `GET /users/me/time-summary`
- 遵循现有代码模式: `AsyncSession` + `get_db` + `get_current_user`
- 在 `main.py` 注册 `time_logs_router`

- [ ] 完成后运行测试并 commit: `feat(sp1): add time tracking API`

---

### Task 7: 批量操作 API

**Files:**
- Modify: `backend/app/work_items/router.py`
- Modify: `backend/app/work_items/schemas.py`
- Create: `backend/tests/test_bulk_operations_api.py`

- [ ] **Step 1: 在 schemas.py 中添加 BulkOperationRequest 和 BulkOperationResponse**

```python
class BulkOperationRequest(BaseModel):
    work_item_ids: list[uuid.UUID]
    action: str  # update | delete | move_to_sprint
    changes: dict | None = None  # for update action
    sprint_id: uuid.UUID | None = None  # for move_to_sprint


class BulkOperationResult(BaseModel):
    success: int
    failed: int
    errors: list[dict]
```

- [ ] **Step 2: 在 router.py 中添加 bulk 端点**

```python
@router.post("/bulk", response_model=BulkOperationResult)
async def bulk_operation(
    data: BulkOperationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if len(data.work_item_ids) > 100:
        raise HTTPException(status_code=400, detail="单次最多操作 100 条")
    success = 0
    errors = []
    for wid in data.work_item_ids:
        result = await db.execute(select(WorkItem).where(WorkItem.id == wid))
        wi = result.scalar_one_or_none()
        if not wi:
            errors.append({"id": str(wid), "reason": "不存在"})
            continue
        try:
            if data.action == "delete":
                await db.delete(wi)
            elif data.action == "update" and data.changes:
                for field, value in data.changes.items():
                    setattr(wi, field, getattr(value, "value", value) if hasattr(value, "value") else value)
            elif data.action == "move_to_sprint" and data.sprint_id:
                from app.models.sprint import SprintItem
                si = SprintItem(
                    sprint_id=data.sprint_id,
                    work_item_id=wi.id,
                    item_type="work_item",
                )
                db.add(si)
            success += 1
        except Exception as exc:
            errors.append({"id": str(wid), "reason": str(exc)})
    await db.flush()
    return BulkOperationResult(success=success, failed=len(errors), errors=errors)
```

- [ ] **Step 3: 编写测试并 commit**

---

### Task 8: 子任务 API 扩展

**Files:**
- Modify: `backend/app/work_items/router.py`

WorkItem 模型已有 `parent_id` 和 `children` relationship。只需添加两个端点:

```python
@router.get("/{work_item_id}/children", response_model=list[WorkItemResponse])
async def list_children(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WorkItem).where(WorkItem.parent_id == work_item_id))
    return result.scalars().all()


@router.get("/{work_item_id}/tree", response_model=dict)
async def get_subtree(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WorkItem).where(WorkItem.id == work_item_id))
    wi = result.scalar_one_or_none()
    if not wi:
        raise HTTPException(status_code=404, detail="事项不存在")

    async def _build_tree(item_id):
        r = await db.execute(select(WorkItem).where(WorkItem.id == item_id))
        item = r.scalar_one_or_none()
        if not item:
            return None
        cr = await db.execute(select(WorkItem).where(WorkItem.parent_id == item_id))
        children = cr.scalars().all()
        data = WorkItemResponse.model_validate(item).model_dump()
        data["children"] = [await _build_tree(c.id) for c in children]
        return data

    return await _build_tree(work_item_id)
```

编写测试验证子任务创建和树查询，commit: `feat(sp1): add sub-task children and tree endpoints`

---

### Task 9: WorkItem Schemas 更新

**Files:**
- Modify: `backend/app/work_items/schemas.py`

- [ ] **Step 1: 在 WorkItemCreate 中添加新字段**

```python
    start_date: date | None = None
    original_estimate: float | None = None
    remaining_estimate: float | None = None
    custom_fields: dict | None = None  # {"field_key": value, ...}
```

- [ ] **Step 2: 在 WorkItemUpdate 中添加新字段**

```python
    start_date: date | None = None
    original_estimate: float | None = None
    remaining_estimate: float | None = None
    custom_fields: dict | None = None
```

- [ ] **Step 3: 在 WorkItemResponse 中添加新字段**

```python
    start_date: date | None = None
    original_estimate: float | None = None
    remaining_estimate: float | None = None
    completion_percentage: float = 0.0
    custom_fields: dict | None = None
```

- [ ] **Step 4: 更新 router 中的 create/update 方法**

在 `create_work_item` 和 `update_work_item` 中，`flush` 后调用:
```python
    from app.custom_fields.service import save_custom_field_values, load_custom_field_values
    if data.custom_fields:
        await save_custom_field_values(db, work_item.id, work_item.project_id, data.custom_fields)
    # After refresh, load custom fields
    custom_fields = await load_custom_field_values(db, work_item.id)
    response = WorkItemResponse.model_validate(work_item)
    response.custom_fields = custom_fields or None
    return response
```

注意: 需要将 router 中的 `return work_item` 改为先构建 response 再返回，以便注入 `custom_fields`。

- [ ] **Step 5: 运行全部已有测试确认不破坏**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/ -v --tb=short`
Expected: 所有已有测试仍通过

- [ ] **Step 6: Commit**

```bash
git add backend/app/work_items/
git commit -m "feat(sp1): extend work item schemas with dates, estimates, custom fields"
```

---

### Task 10: 前端 — API Client 扩展

**Files:**
- Modify: `frontend/src/api/client.js`

在 `client.js` 中添加三个 API 对象:

```javascript
export const customFieldsApi = {
  list: (projectId) => client.get(`/projects/${projectId}/custom-fields`),
  create: (projectId, data) => client.post(`/projects/${projectId}/custom-fields`, data),
  update: (projectId, fieldId, data) => client.put(`/projects/${projectId}/custom-fields/${fieldId}`, data),
  delete: (projectId, fieldId) => client.delete(`/projects/${projectId}/custom-fields/${fieldId}`),
};

export const filtersApi = {
  search: (data) => client.post('/filters/search', data),
  list: () => client.get('/filters/'),
  create: (data) => client.post('/filters/', data),
  delete: (id) => client.delete(`/filters/${id}`),
};

export const timeLogsApi = {
  list: (workItemId) => client.get(`/work-items/${workItemId}/time-logs`),
  create: (workItemId, data) => client.post(`/work-items/${workItemId}/time-logs`, data),
  delete: (workItemId, logId) => client.delete(`/work-items/${workItemId}/time-logs/${logId}`),
  summary: (params) => client.get('/users/me/time-summary', { params }),
};
```

同时在 `workItemsApi` 中添加:
```javascript
  bulk: (data) => client.post('/work-items/bulk', data),
  children: (id) => client.get(`/work-items/${id}/children`),
  tree: (id) => client.get(`/work-items/${id}/tree`),
```

Commit: `feat(sp1): add API client methods for custom fields, filters, time logs, bulk ops`

---

### Task 11: 前端 — 高级筛选器组件

**Files:**
- Create: `frontend/src/components/FilterBar.jsx`

实现筛选器 UI:
- 每行: 字段选择下拉 → 操作符下拉 → 值输入
- 添加/删除条件行按钮
- AND/OR 切换
- "保存筛选器"按钮（弹出命名对话框）
- 已保存筛选器列表（侧边栏快速访问）

使用 Tailwind CSS 构建样式，遵循现有页面风格（参考 WorkItems.jsx）。

Commit: `feat(sp1): add FilterBar component for advanced search`

---

### Task 12: 前端 — 看板视图

**Files:**
- Create: `frontend/src/components/KanbanBoard.jsx`
- Modify: `frontend/src/pages/WorkItems.jsx`

安装依赖:
```bash
cd /Users/woyin/Documents/DevelopmentRepository/RDTools/frontend && npm install @hello-pangea/dnd
```

KanbanBoard 组件:
- Props: `items`, `onStatusChange`, `filters`
- 按 WorkItemStatus 枚举分列（7 列）
- 每列使用 `<Droppable>`, 每个卡片使用 `<Draggable>`
- 卡片显示: 标题、类型标签、优先级色标、指派人
- `onDragEnd` 回调调用 `PATCH /work-items/{id}/status`
- 支持列折叠

在 WorkItems.jsx 中添加视图切换: 列表 | 看板 | 时间线

Commit: `feat(sp1): add KanbanBoard component with drag-and-drop`

---

### Task 13: 前端 — 甘特图/时间线视图

**Files:**
- Create: `frontend/src/components/GanttChart.jsx`

甘特图组件:
- Props: `items`, `onItemClick`
- 横轴为时间线，纵轴为工作项列表
- 每个工作项渲染为横向条（start_date → due_date）
- 颜色按工作项类型区分
- 依赖关系箭头（基于 WorkItemLink 的 blocks/blocked_by 类型）
- 日/周/月缩放切换
- 点击条形打开工作项详情

先评估 `gantt-task-react` 的 React 19 兼容性，不兼容则基于 SVG 自绘。

Commit: `feat(sp1): add GanttChart timeline view component`

---

### Task 14: 前端 — 工时追踪 UI

**Files:**
- Create: `frontend/src/components/TimeLogPanel.jsx`
- Modify: `frontend/src/pages/WorkItems.jsx` (工作项详情面板中集成)

TimeLogPanel 组件:
- 工时进度条（已用 / 估算）
- "记录工时"按钮 → 弹出表单（日期、小时数、活动类型、描述）
- 工时记录列表

Commit: `feat(sp1): add TimeLogPanel for time tracking`

---

### Task 15: 前端 — 批量操作 UI + 集成

**Files:**
- Modify: `frontend/src/pages/WorkItems.jsx`

在 WorkItems.jsx 中集成:
- 列表视图增加复选框
- 选中后显示批量操作工具栏（修改状态、指派人、优先级；删除；移入冲刺）
- 视图切换标签（列表 | 看板 | 时间线）
- 高级筛选器（FilterBar 组件）
- 工作项详情面板中集成 TimeLogPanel 和自定义字段

Commit: `feat(sp1): integrate all views, bulk ops, and filters into WorkItems page`

---

### Task 16: 端到端验证

- [ ] **Step 1: 运行全部后端测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/ -v`
Expected: All passed

- [ ] **Step 2: 启动后端**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m uvicorn app.main:app --reload --port 8000`

- [ ] **Step 3: 启动前端**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/frontend && npm run dev`

- [ ] **Step 4: 手动验收 spec 中的 10 条验收标准**

按 spec SP1 验收标准逐条验证。

- [ ] **Step 5: Commit 最终状态**

```bash
git commit --allow-empty -m "chore(sp1): SP1 work item experience upgrade complete"
```

---

## Self-Review Checklist

**1. Spec coverage:**
- ✅ 自定义字段引擎 → Task 1, 4, 9
- ✅ 高级搜索与筛选 → Task 5, 11
- ✅ 拖拽看板 → Task 12
- ✅ 甘特图/时间线 → Task 13 (WorkItem 已有 start_date/due_date)
- ✅ 工时追踪 → Task 3, 6, 14
- ✅ 子任务层级 → Task 8 (WorkItem 已有 parent_id/children)
- ✅ 批量操作 → Task 7, 15
- ✅ 数据库迁移 → Task 3
- ✅ 验收标准 → Task 16

**2. Placeholder scan:** 无 TBD/TODO。所有 task 有完整代码或明确模式指引。

**3. Type consistency:** 模型中 `field_type: Mapped[str]` 与 enum `CustomFieldType` 对应；`options` 使用 JSON Text 存储；schemas 使用 Pydantic enum 类型。所有 UUID 类型一致使用 `uuid.UUID`。
