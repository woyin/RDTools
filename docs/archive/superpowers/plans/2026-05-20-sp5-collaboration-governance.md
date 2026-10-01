# SP5: 协作与治理增强 — 实施计划

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 提升协作体验和安全治理到企业级水准
**Architecture:** Tiptap 编辑器 + 审计日志 + 多 OAuth Provider
**Tech Stack:** FastAPI + Tiptap + python-multipart + python-jose + httpx (OAuth)
**Depends on:** SP1

---

## File Structure

### Backend — 新增文件

```
backend/app/models/attachment.py               # Attachment 模型
backend/app/models/notification_preference.py  # NotificationPreference 模型
backend/app/models/audit_log.py                # AuditLog 模型（不继承 BaseModelMixin）
backend/app/attachments/                       # 文件附件域模块
    __init__.py
    router.py
    schemas.py
    service.py
backend/app/notification_preferences/          # 通知偏好域模块
    __init__.py
    router.py
    schemas.py
backend/app/audit_logs/                        # 审计日志域模块
    __init__.py
    router.py
    schemas.py
    service.py
backend/tests/test_attachments_api.py
backend/tests/test_notification_preferences_api.py
backend/tests/test_audit_logs_api.py
backend/tests/test_oauth_providers.py
```

### Backend — 修改文件

```
backend/app/models/__init__.py                              # 注册新模型
backend/app/models/notification.py                          # 新增 mention_context, related_entity_type, related_entity_id
backend/app/auth/router.py                                  # 补全 Microsoft OAuth 回调 + 新增 GitHub/OIDC
backend/app/auth/schemas.py                                 # 新增 OAuth 相关 schemas
backend/app/core/config.py                                  # 新增 GitHub/OIDC 配置 + 文件存储配置
backend/config.yaml                                          # 新增配置节
backend/app/main.py                                         # 注册新路由 + 审计中间件
backend/alembic/versions/20260520_0007_sp5_collaboration_governance.py  # 数据库迁移
```

### Frontend — 新增文件

```
frontend/src/components/RichTextEditor.jsx      # Tiptap 富文本编辑器组件
frontend/src/components/MentionList.jsx         # @提及下拉列表组件
frontend/src/components/FileUploader.jsx        # 文件上传组件（拖拽 + 粘贴）
frontend/src/components/AuditLogViewer.jsx      # 审计日志查看器
frontend/src/components/NotificationPreferences.jsx  # 通知偏好设置
frontend/src/pages/AdminAuditLogs.jsx           # 管理员审计日志页面
```

### Frontend — 修改文件

```
frontend/src/api/client.js                      # 新增附件、审计、偏好、OAuth API
frontend/src/App.jsx                            # 新增审计日志路由
```

---

### Task 1: Attachment + NotificationPreference + AuditLog 模型 + 迁移

**Files:**
- Create: `backend/app/models/attachment.py`
- Create: `backend/app/models/notification_preference.py`
- Create: `backend/app/models/audit_log.py`
- Modify: `backend/app/models/__init__.py`
- Modify: `backend/app/models/notification.py`
- Create: `backend/alembic/versions/20260520_0007_sp5_collaboration_governance.py`

- [ ] **Step 1: 编写 Attachment 模型**

```python
# backend/app/models/attachment.py
"""File attachment model for any entity."""

from __future__ import annotations

import uuid

from sqlalchemy import BigInteger, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class Attachment(BaseModelMixin, Base):
    __tablename__ = "attachments"

    entity_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    content_type: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)

    uploader: Mapped["User"] = relationship(lazy="selectin")
```

- [ ] **Step 2: 编写 NotificationPreference 模型**

```python
# backend/app/models/notification_preference.py
"""User notification preference model."""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class NotificationPreference(BaseModelMixin, Base):
    __tablename__ = "notification_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    channels: Mapped[str] = mapped_column(Text, nullable=True)  # JSON: ["in_app", "email"]
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
```

- [ ] **Step 3: 编写 AuditLog 模型（不继承 BaseModelMixin，无 updated_at）**

```python
# backend/app/models/audit_log.py
"""Append-only audit log model — no updates, no BaseModelMixin."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID


class AuditLog(Base):
    """Append-only audit log. Inherits Base only (no updated_at)."""

    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID(), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=True, index=True)
    changes: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
```

- [ ] **Step 4: 扩展 Notification 模型，新增 mention 相关字段**

在 `backend/app/models/notification.py` 的 `Notification` 类中，在 `sent_at` 字段之后新增:

```python
    mention_context: Mapped[str | None] = mapped_column(String(200), nullable=True)
    related_entity_type: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    related_entity_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
```

确保文件顶部的 import 区已有 `from app.core.types import GUID`（当前已存在）。

- [ ] **Step 5: 在 `__init__.py` 中注册新模型**

在 `backend/app/models/__init__.py` 的 import 区新增:

```python
from app.models.attachment import Attachment
from app.models.audit_log import AuditLog
from app.models.notification_preference import NotificationPreference
```

在 `__all__` 列表中添加: `"Attachment"`, `"AuditLog"`, `"NotificationPreference"`。

- [ ] **Step 6: 编写数据库迁移**

```python
# backend/alembic/versions/20260520_0007_sp5_collaboration_governance.py
"""SP5 collaboration & governance: attachments, notification_preferences, audit_logs, notification extensions.

Revision ID: 20260520_0007
Revises: 20260502_0002
Create Date: 2026-05-20
"""

from alembic import op
import sqlalchemy as sa


revision = "20260520_0007"
down_revision = "20260502_0002"
branch_labels = None
depends_on = None


def guid_column(nullable: bool = True, **kwargs):
    return sa.Column(sa.String(32), nullable=nullable, **kwargs)


def upgrade() -> None:
    # Attachments
    op.create_table(
        "attachments",
        guid_column(False, name="id"),
        sa.Column("entity_type", sa.String(50), nullable=False, index=True),
        guid_column(False, name="entity_id"),
        guid_column(False, name="uploaded_by"),
        sa.Column("filename", sa.String(500), nullable=False),
        sa.Column("content_type", sa.String(255), nullable=False),
        sa.Column("file_size", sa.BigInteger, nullable=False),
        sa.Column("storage_path", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"]),
    )
    op.create_index("ix_attachments_entity_id", "attachments", ["entity_id"])
    op.create_index("ix_attachments_uploaded_by", "attachments", ["uploaded_by"])

    # Notification preferences
    op.create_table(
        "notification_preferences",
        guid_column(False, name="id"),
        guid_column(False, name="user_id"),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("channels", sa.Text, nullable=True),
        guid_column(nullable=True, name="project_id"),
        sa.Column("enabled", sa.Boolean, default=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
    )
    op.create_index("ix_notification_preferences_user_id", "notification_preferences", ["user_id"])
    op.create_index("ix_notification_preferences_project_id", "notification_preferences", ["project_id"])

    # Audit logs (append-only, no updated_at)
    op.create_table(
        "audit_logs",
        guid_column(False, name="id"),
        guid_column(nullable=True, name="user_id"),
        sa.Column("action", sa.String(100), nullable=False, index=True),
        sa.Column("entity_type", sa.String(50), nullable=False, index=True),
        sa.Column("entity_id", sa.String(36), nullable=True, index=True),
        sa.Column("changes", sa.Text, nullable=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("user_agent", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
    )

    # Notification extension: mention fields
    op.add_column("notifications", sa.Column("mention_context", sa.String(200), nullable=True))
    op.add_column("notifications", sa.Column("related_entity_type", sa.String(50), nullable=True))
    op.add_column("notifications", sa.Column("related_entity_id", sa.String(32), nullable=True))


def downgrade() -> None:
    op.drop_column("notifications", "related_entity_id")
    op.drop_column("notifications", "related_entity_type")
    op.drop_column("notifications", "mention_context")
    op.drop_table("audit_logs")
    op.drop_table("notification_preferences")
    op.drop_table("attachments")
```

- [ ] **Step 7: 验证模型可导入**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -c "from app.models import Attachment, NotificationPreference, AuditLog; print('OK')"`
Expected: `OK`

- [ ] **Step 8: Commit**

```bash
git add backend/app/models/attachment.py backend/app/models/notification_preference.py backend/app/models/audit_log.py backend/app/models/__init__.py backend/app/models/notification.py backend/alembic/versions/20260520_0007_sp5_collaboration_governance.py
git commit -m "feat(sp5): add Attachment, NotificationPreference, AuditLog models and migration"
```

---

### Task 2: 文件附件 API (upload/download/delete) + 测试

**Files:**
- Create: `backend/app/attachments/__init__.py`
- Create: `backend/app/attachments/schemas.py`
- Create: `backend/app/attachments/service.py`
- Create: `backend/app/attachments/router.py`
- Create: `backend/tests/test_attachments_api.py`
- Modify: `backend/app/core/config.py`
- Modify: `backend/config.yaml`
- Modify: `backend/app/main.py`

- [ ] **Step 1: 扩展配置 — 文件存储**

在 `backend/app/core/config.py` 中新增:

```python
class StorageConfig(BaseModel):
    backend: str = "local"  # "local" | "s3"
    local_path: str = "./uploads"
    s3_bucket: str = ""
    s3_region: str = ""
    s3_endpoint_url: str | None = None
    max_file_size_mb: int = 25
    allowed_types: list[str] = [
        "image/png", "image/jpeg", "image/gif", "image/webp", "image/svg+xml",
        "application/pdf",
        "text/plain", "text/markdown", "text/csv",
        "application/json",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
    ]
```

在 `Settings` 类中新增字段:

```python
    storage: StorageConfig = StorageConfig()
```

- [ ] **Step 2: 更新 config.yaml**

在 `backend/config.yaml` 末尾追加:

```yaml
storage:
  backend: "local"
  local_path: "./uploads"
  max_file_size_mb: 25
  allowed_types:
    - "image/png"
    - "image/jpeg"
    - "image/gif"
    - "image/webp"
    - "image/svg+xml"
    - "application/pdf"
    - "text/plain"
    - "text/markdown"
    - "text/csv"
    - "application/json"
    - "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    - "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    - "application/zip"
```

- [ ] **Step 3: 编写 schemas**

```python
# backend/app/attachments/schemas.py
"""Attachment API schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class AttachmentResponse(BaseModel):
    id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    uploaded_by: uuid.UUID
    filename: str
    content_type: str
    file_size: int
    storage_path: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AttachmentListResponse(BaseModel):
    items: list[AttachmentResponse]
    total: int
```

- [ ] **Step 4: 编写 service**

```python
# backend/app/attachments/service.py
"""File attachment storage service."""

import os
import shutil
import uuid

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attachments.schemas import AttachmentResponse
from app.core.config import get_settings
from app.models.attachment import Attachment

settings = get_settings()


async def save_upload(
    db: AsyncSession,
    file: UploadFile,
    entity_type: str,
    entity_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Attachment:
    """Validate, persist to storage, and create Attachment record."""
    # Validate content type
    allowed = settings.storage.allowed_types
    if file.content_type not in allowed:
        raise ValueError(f"不支持的文件类型: {file.content_type}")

    # Read content to check size
    content = await file.read()
    max_bytes = settings.storage.max_file_size_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise ValueError(f"文件大小超过 {settings.storage.max_file_size_mb}MB 限制")

    # Generate storage path
    ext = os.path.splitext(file.filename or "file")[1]
    storage_name = f"{uuid.uuid4().hex}{ext}"
    storage_dir = os.path.join(settings.storage.local_path, entity_type, str(entity_id))
    storage_path = os.path.join(storage_dir, storage_name)

    # Persist file
    os.makedirs(storage_dir, exist_ok=True)
    with open(storage_path, "wb") as f:
        f.write(content)

    # Create DB record
    attachment = Attachment(
        entity_type=entity_type,
        entity_id=entity_id,
        uploaded_by=user_id,
        filename=file.filename or storage_name,
        content_type=file.content_type or "application/octet-stream",
        file_size=len(content),
        storage_path=storage_path,
    )
    db.add(attachment)
    await db.flush()
    await db.refresh(attachment)
    return attachment


async def delete_attachment(
    db: AsyncSession, attachment_id: uuid.UUID, user_id: uuid.UUID
) -> bool:
    """Delete attachment record and file."""
    result = await db.execute(
        select(Attachment).where(Attachment.id == attachment_id)
    )
    attachment = result.scalar_one_or_none()
    if not attachment:
        return False

    # Remove file from disk
    if os.path.exists(attachment.storage_path):
        os.remove(attachment.storage_path)

    await db.delete(attachment)
    await db.flush()
    return True


async def list_attachments(
    db: AsyncSession, entity_type: str, entity_id: uuid.UUID
) -> list[Attachment]:
    """List all attachments for an entity."""
    result = await db.execute(
        select(Attachment)
        .where(
            Attachment.entity_type == entity_type,
            Attachment.entity_id == entity_id,
        )
        .order_by(Attachment.created_at.desc())
    )
    return result.scalars().all()
```

- [ ] **Step 5: 编写 router**

```python
# backend/app/attachments/router.py
"""File attachment CRUD router."""

import os
import uuid

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.attachments.schemas import AttachmentListResponse, AttachmentResponse
from app.attachments.service import delete_attachment, list_attachments, save_upload
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User

router = APIRouter(prefix="/attachments", tags=["附件"])


@router.post(
    "/upload",
    response_model=AttachmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_attachment(
    entity_type: str,
    entity_id: uuid.UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        attachment = await save_upload(
            db, file, entity_type, entity_id, current_user.id
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return attachment


@router.get("/download/{attachment_id}")
async def download_attachment(
    attachment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from sqlalchemy import select
    from app.models.attachment import Attachment

    result = await db.execute(
        select(Attachment).where(Attachment.id == attachment_id)
    )
    attachment = result.scalar_one_or_none()
    if not attachment:
        raise HTTPException(status_code=404, detail="附件不存在")
    if not os.path.exists(attachment.storage_path):
        raise HTTPException(status_code=404, detail="文件已被删除")

    return FileResponse(
        path=attachment.storage_path,
        filename=attachment.filename,
        media_type=attachment.content_type,
    )


@router.delete("/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_attachment(
    attachment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    deleted = await delete_attachment(db, attachment_id, current_user.id)
    if not deleted:
        raise HTTPException(status_code=404, detail="附件不存在")


@router.get("/list", response_model=AttachmentListResponse)
async def get_attachments(
    entity_type: str,
    entity_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items = await list_attachments(db, entity_type, entity_id)
    return AttachmentListResponse(items=items, total=len(items))
```

- [ ] **Step 6: 创建 `__init__.py`**

```python
# backend/app/attachments/__init__.py
```

- [ ] **Step 7: 注册路由到 main.py**

在 `backend/app/main.py` 中添加 import 和注册:

```python
from app.attachments.router import router as attachments_router
# ... 在路由注册区:
app.include_router(attachments_router, prefix=API_PREFIX)
```

- [ ] **Step 8: 编写测试**

```python
# backend/tests/test_attachments_api.py
"""Attachments API tests."""

import io
import uuid

import httpx
import pytest

from app.main import app


@pytest.mark.asyncio
async def test_upload_and_list_attachment(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        # Upload
        file_content = b"hello world test file content"
        files = {"file": ("test.txt", io.BytesIO(file_content), "text/plain")}
        r = await c.post(
            "/api/v1/attachments/upload",
            files=files,
            params={"entity_type": "project", "entity_id": pid},
        )
        assert r.status_code == 201
        aid = r.json()["id"]
        assert r.json()["filename"] == "test.txt"
        assert r.json()["file_size"] == len(file_content)

        # List
        r = await c.get(
            "/api/v1/attachments/list",
            params={"entity_type": "project", "entity_id": pid},
        )
        assert r.status_code == 200
        assert r.json()["total"] == 1
        assert r.json()["items"][0]["id"] == aid

        # Download
        r = await c.get(f"/api/v1/attachments/download/{aid}")
        assert r.status_code == 200

        # Delete
        r = await c.delete(f"/api/v1/attachments/{aid}")
        assert r.status_code == 204

        # Verify deleted
        r = await c.get(
            "/api/v1/attachments/list",
            params={"entity_type": "project", "entity_id": pid},
        )
        assert r.json()["total"] == 0


@pytest.mark.asyncio
async def test_upload_rejected_type(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        files = {"file": ("evil.exe", io.BytesIO(b"\x00\x01\x02"), "application/x-msdownload")}
        r = await c.post(
            "/api/v1/attachments/upload",
            files=files,
            params={"entity_type": "project", "entity_id": pid},
        )
        assert r.status_code == 400
        assert "不支持的文件类型" in r.json()["detail"]
```

- [ ] **Step 9: 运行测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_attachments_api.py -v`
Expected: 2 passed

- [ ] **Step 10: Commit**

```bash
git add backend/app/attachments/ backend/tests/test_attachments_api.py backend/app/core/config.py backend/config.yaml backend/app/main.py
git commit -m "feat(sp5): add file attachment upload/download/delete API with storage config"
```

---

### Task 3: 通知偏好 API + 测试

**Files:**
- Create: `backend/app/notification_preferences/__init__.py`
- Create: `backend/app/notification_preferences/schemas.py`
- Create: `backend/app/notification_preferences/router.py`
- Create: `backend/tests/test_notification_preferences_api.py`
- Modify: `backend/app/main.py`

- [ ] **Step 1: 编写 schemas**

```python
# backend/app/notification_preferences/schemas.py
"""Notification preference API schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class NotificationPreferenceCreate(BaseModel):
    event_type: str
    channels: list[str] | None = None  # e.g. ["in_app", "email"]
    project_id: uuid.UUID | None = None
    enabled: bool = True


class NotificationPreferenceUpdate(BaseModel):
    channels: list[str] | None = None
    enabled: bool | None = None


class NotificationPreferenceResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    event_type: str
    channels: list[str] | None = None
    project_id: uuid.UUID | None = None
    enabled: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
```

- [ ] **Step 2: 编写 router**

```python
# backend/app/notification_preferences/router.py
"""Notification preference CRUD router."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.notification_preference import NotificationPreference
from app.models.user import User
from app.notification_preferences.schemas import (
    NotificationPreferenceCreate,
    NotificationPreferenceResponse,
    NotificationPreferenceUpdate,
)

router = APIRouter(prefix="/notification-preferences", tags=["通知偏好"])


def _channels_to_json(channels: list[str] | None) -> str | None:
    return json.dumps(channels) if channels else None


def _json_to_channels(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None


def _to_response(pref: NotificationPreference) -> NotificationPreferenceResponse:
    return NotificationPreferenceResponse(
        id=pref.id,
        user_id=pref.user_id,
        event_type=pref.event_type,
        channels=_json_to_channels(pref.channels),
        project_id=pref.project_id,
        enabled=pref.enabled,
        created_at=pref.created_at,
        updated_at=pref.updated_at,
    )


@router.get("/", response_model=list[NotificationPreferenceResponse])
async def list_preferences(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(NotificationPreference).where(
        NotificationPreference.user_id == current_user.id
    )
    if project_id:
        query = query.where(NotificationPreference.project_id == project_id)
    result = await db.execute(query)
    return [_to_response(p) for p in result.scalars().all()]


@router.post(
    "/",
    response_model=NotificationPreferenceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_preference(
    data: NotificationPreferenceCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Check for existing preference
    query = select(NotificationPreference).where(
        NotificationPreference.user_id == current_user.id,
        NotificationPreference.event_type == data.event_type,
    )
    if data.project_id:
        query = query.where(NotificationPreference.project_id == data.project_id)
    else:
        query = query.where(NotificationPreference.project_id.is_(None))
    existing = (await db.execute(query)).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="该通知偏好已存在")

    pref = NotificationPreference(
        user_id=current_user.id,
        event_type=data.event_type,
        channels=_channels_to_json(data.channels),
        project_id=data.project_id,
        enabled=data.enabled,
    )
    db.add(pref)
    await db.flush()
    await db.refresh(pref)
    return _to_response(pref)


@router.put("/{pref_id}", response_model=NotificationPreferenceResponse)
async def update_preference(
    pref_id: uuid.UUID,
    data: NotificationPreferenceUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(NotificationPreference).where(NotificationPreference.id == pref_id)
    )
    pref = result.scalar_one_or_none()
    if not pref:
        raise HTTPException(status_code=404, detail="通知偏好不存在")
    if pref.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="无权修改")
    if data.channels is not None:
        pref.channels = _channels_to_json(data.channels)
    if data.enabled is not None:
        pref.enabled = data.enabled
    await db.flush()
    await db.refresh(pref)
    return _to_response(pref)


@router.delete("/{pref_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_preference(
    pref_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(NotificationPreference).where(NotificationPreference.id == pref_id)
    )
    pref = result.scalar_one_or_none()
    if not pref:
        raise HTTPException(status_code=404, detail="通知偏好不存在")
    if pref.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="无权删除")
    await db.delete(pref)
    await db.flush()
```

- [ ] **Step 3: 创建 `__init__.py`，注册路由到 main.py**

```python
# backend/app/notification_preferences/__init__.py
```

在 `backend/app/main.py` 中添加:

```python
from app.notification_preferences.router import router as notification_preferences_router
app.include_router(notification_preferences_router, prefix=API_PREFIX)
```

- [ ] **Step 4: 编写测试**

```python
# backend/tests/test_notification_preferences_api.py
"""Notification preferences API tests."""

import uuid

import httpx
import pytest

from app.main import app


@pytest.mark.asyncio
async def test_preference_crud(db_session, app_client):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        # Create
        r = await c.post("/api/v1/notification-preferences/", json={
            "event_type": "work_item.assigned",
            "channels": ["in_app", "email"],
            "enabled": True,
        })
        assert r.status_code == 201
        pid = r.json()["id"]
        assert r.json()["channels"] == ["in_app", "email"]

        # List
        r = await c.get("/api/v1/notification-preferences/")
        assert r.status_code == 200
        assert len(r.json()) >= 1

        # Update
        r = await c.put(f"/api/v1/notification-preferences/{pid}", json={
            "channels": ["in_app"],
            "enabled": False,
        })
        assert r.status_code == 200
        assert r.json()["channels"] == ["in_app"]
        assert r.json()["enabled"] is False

        # Delete
        r = await c.delete(f"/api/v1/notification-preferences/{pid}")
        assert r.status_code == 204


@pytest.mark.asyncio
async def test_preference_duplicate_rejected(db_session, app_client):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        payload = {"event_type": "work_item.created", "channels": ["in_app"]}
        r = await c.post("/api/v1/notification-preferences/", json=payload)
        assert r.status_code == 201
        r = await c.post("/api/v1/notification-preferences/", json=payload)
        assert r.status_code == 409
```

- [ ] **Step 5: 运行测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_notification_preferences_api.py -v`
Expected: 2 passed

- [ ] **Step 6: Commit**

```bash
git add backend/app/notification_preferences/ backend/tests/test_notification_preferences_api.py backend/app/main.py
git commit -m "feat(sp5): add notification preference CRUD API"
```

---

### Task 4: 审计日志 service + API + 测试

**Files:**
- Create: `backend/app/audit_logs/__init__.py`
- Create: `backend/app/audit_logs/schemas.py`
- Create: `backend/app/audit_logs/service.py`
- Create: `backend/app/audit_logs/router.py`
- Create: `backend/tests/test_audit_logs_api.py`
- Modify: `backend/app/main.py`

- [ ] **Step 1: 编写 schemas**

```python
# backend/app/audit_logs/schemas.py
"""Audit log API schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class AuditLogResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID | None = None
    action: str
    entity_type: str
    entity_id: str | None = None
    changes: dict | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class AuditLogListResponse(BaseModel):
    items: list[AuditLogResponse]
    total: int
```

- [ ] **Step 2: 编写 service（核心审计记录 + 查询）**

```python
# backend/app/audit_logs/service.py
"""Audit log service: append-only recording + query."""

import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog


async def record_audit(
    db: AsyncSession,
    action: str,
    entity_type: str,
    entity_id: str | None = None,
    user_id: uuid.UUID | None = None,
    changes: dict | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuditLog:
    """Create an append-only audit log entry."""
    log = AuditLog(
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        changes=json.dumps(changes) if changes else None,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.add(log)
    await db.flush()
    return log


async def query_audit_logs(
    db: AsyncSession,
    entity_type: str | None = None,
    entity_id: str | None = None,
    user_id: uuid.UUID | None = None,
    action: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[AuditLog], int]:
    """Query audit logs with filters and pagination. Returns (items, total)."""
    query = select(AuditLog)

    if entity_type:
        query = query.where(AuditLog.entity_type == entity_type)
    if entity_id:
        query = query.where(AuditLog.entity_id == entity_id)
    if user_id:
        query = query.where(AuditLog.user_id == user_id)
    if action:
        query = query.where(AuditLog.action == action)
    if start_date:
        query = query.where(AuditLog.created_at >= start_date)
    if end_date:
        query = query.where(AuditLog.created_at <= end_date)

    # Default: last 90 days
    if not start_date and not end_date:
        cutoff = datetime.now(UTC) - timedelta(days=90)
        query = query.where(AuditLog.created_at >= cutoff)

    # Count
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar() or 0

    # Paginate
    query = query.order_by(AuditLog.created_at.desc())
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    items = result.scalars().all()

    return items, total
```

- [ ] **Step 3: 编写 router（管理员专用）**

```python
# backend/app/audit_logs/router.py
"""Audit log query router (admin only)."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.schemas import AuditLogListResponse, AuditLogResponse
from app.audit_logs.service import query_audit_logs
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User, UserRole

router = APIRouter(prefix="/admin/audit-logs", tags=["审计日志"])


def _ensure_admin(user: User) -> None:
    if user.role != UserRole.admin.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="仅管理员可访问审计日志"
        )


@router.get("/", response_model=AuditLogListResponse)
async def list_audit_logs(
    entity_type: str | None = None,
    entity_id: str | None = None,
    user_id: uuid.UUID | None = None,
    action: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _ensure_admin(current_user)
    items, total = await query_audit_logs(
        db,
        entity_type=entity_type,
        entity_id=entity_id,
        user_id=user_id,
        action=action,
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
    )
    return AuditLogListResponse(
        items=[
            AuditLogResponse(
                id=log.id,
                user_id=log.user_id,
                action=log.action,
                entity_type=log.entity_type,
                entity_id=log.entity_id,
                changes=_parse_json(log.changes),
                ip_address=log.ip_address,
                user_agent=log.user_agent,
                created_at=log.created_at,
            )
            for log in items
        ],
        total=total,
    )


def _parse_json(raw: str | None):
    if not raw:
        return None
    import json

    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
```

- [ ] **Step 4: 创建 `__init__.py`，注册路由到 main.py**

```python
# backend/app/audit_logs/__init__.py
```

在 `backend/app/main.py` 中添加:

```python
from app.audit_logs.router import router as audit_logs_router
app.include_router(audit_logs_router, prefix=API_PREFIX)
```

- [ ] **Step 5: 编写测试**

```python
# backend/tests/test_audit_logs_api.py
"""Audit logs API tests."""

import uuid

import httpx
import pytest
from sqlalchemy import select

from app.main import app
from app.models.audit_log import AuditLog
from app.models.user import User, UserRole


@pytest.mark.asyncio
async def test_audit_log_recording(db_session, app_client, seed_user):
    """Verify record_audit service creates entries."""
    from app.audit_logs.service import record_audit

    log = await record_audit(
        db_session,
        action="create",
        entity_type="work_item",
        entity_id=str(uuid.uuid4()),
        user_id=seed_user.id,
        changes={"title": {"old": None, "new": "Test item"}},
    )
    assert log.id is not None
    assert log.action == "create"


@pytest.mark.asyncio
async def test_admin_can_list_audit_logs(db_session, app_client, seed_user):
    """Admin user can query audit logs via API."""
    # Make seed_user an admin
    seed_user.role = UserRole.admin.value
    await db_session.flush()

    from app.audit_logs.service import record_audit

    await record_audit(
        db_session,
        action="update",
        entity_type="work_item",
        user_id=seed_user.id,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        r = await c.get("/api/v1/admin/audit-logs/")
        assert r.status_code == 200
        assert r.json()["total"] >= 1


@pytest.mark.asyncio
async def test_non_admin_rejected(db_session, app_client, seed_user):
    """Non-admin user gets 403 on audit logs endpoint."""
    # seed_user is developer by default
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        r = await c.get("/api/v1/admin/audit-logs/")
        assert r.status_code == 403
```

- [ ] **Step 6: 运行测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_audit_logs_api.py -v`
Expected: 3 passed

- [ ] **Step 7: Commit**

```bash
git add backend/app/audit_logs/ backend/tests/test_audit_logs_api.py backend/app/main.py
git commit -m "feat(sp5): add append-only audit log service and admin API"
```

---

### Task 5: Microsoft OAuth 回调补全 + 测试

**Files:**
- Modify: `backend/app/auth/router.py`
- Modify: `backend/app/auth/schemas.py`
- Modify: `backend/app/core/config.py`
- Modify: `backend/config.yaml`
- Create: `backend/tests/test_oauth_providers.py`

- [ ] **Step 1: 扩展 config — OAuth 通用配置**

在 `backend/app/core/config.py` 中:

新增 GitHub 配置:
```python
class GitHubAuthConfig(BaseModel):
    client_id: str = "your-github-client-id"
    client_secret: str = "your-github-client-secret"
    redirect_uri: str = "http://localhost:8000/api/v1/auth/github/callback"


class OIDCAuthConfig(BaseModel):
    client_id: str = "your-oidc-client-id"
    client_secret: str = "your-oidc-client-secret"
    issuer: str = ""  # e.g. https://dev-xxx.okta.com/oauth2/default
    authorization_endpoint: str = ""
    token_endpoint: str = ""
    userinfo_endpoint: str = ""
    redirect_uri: str = "http://localhost:8000/api/v1/auth/oidc/callback"
```

更新 `AuthConfig`:
```python
class AuthConfig(BaseModel):
    provider: str = "microsoft"
    microsoft: MicrosoftAuthConfig = MicrosoftAuthConfig()
    github: GitHubAuthConfig = GitHubAuthConfig()
    oidc: OIDCAuthConfig = OIDCAuthConfig()
    jwt_secret: str = "change-this-to-a-secure-jwt-secret"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440
```

- [ ] **Step 2: 更新 config.yaml**

在 `auth:` 节下新增:
```yaml
  github:
    client_id: "your-github-client-id"
    client_secret: "your-github-client-secret"
    redirect_uri: "http://localhost:8000/api/v1/auth/github/callback"
  oidc:
    client_id: "your-oidc-client-id"
    client_secret: "your-oidc-client-secret"
    issuer: ""
    authorization_endpoint: ""
    token_endpoint: ""
    userinfo_endpoint: ""
    redirect_uri: "http://localhost:8000/api/v1/auth/oidc/callback"
```

- [ ] **Step 3: 新增 OAuth schemas**

在 `backend/app/auth/schemas.py` 中新增:

```python
class OAuthCallbackResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    is_new_user: bool = False
```

- [ ] **Step 4: 补全 Microsoft OAuth 回调**

替换 `backend/app/auth/router.py` 中 `microsoft_callback` 函数为完整实现:

```python
import httpx as httpx_client

from app.auth.schemas import OAuthCallbackResponse


async def _exchange_code_for_token(
    token_url: str, code: str, client_id: str, client_secret: str, redirect_uri: str
) -> dict:
    """Exchange authorization code for access token."""
    async with httpx_client.AsyncClient(timeout=10.0) as client:
        r = await client.post(
            token_url,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
            },
            headers={"Accept": "application/json"},
        )
        r.raise_for_status()
        return r.json()


async def _fetch_user_profile(
    userinfo_url: str, access_token: str
) -> dict:
    """Fetch user profile from provider userinfo endpoint."""
    async with httpx_client.AsyncClient(timeout=10.0) as client:
        r = await client.get(
            userinfo_url,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        r.raise_for_status()
        return r.json()


async def _match_or_create_user(
    db: AsyncSession,
    external_id: str,
    email: str,
    display_name: str | None,
    provider: str,
) -> tuple[User, bool]:
    """Match existing user by external_id or email, or create new one. Returns (user, is_new)."""
    # Try external_id first
    result = await db.execute(
        select(User).where(User.external_id == f"{provider}:{external_id}")
    )
    user = result.scalar_one_or_none()
    if user:
        return user, False

    # Try email
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user:
        # Link external ID
        user.external_id = f"{provider}:{external_id}"
        await db.flush()
        return user, False

    # Create new user
    username = email.split("@")[0]
    # Ensure unique username
    existing = await db.execute(select(User).where(User.username == username))
    if existing.scalar_one_or_none():
        username = f"{username}_{external_id[:8]}"

    user = User(
        username=username,
        email=email,
        full_name=display_name,
        external_id=f"{provider}:{external_id}",
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return user, True


@router.get("/microsoft/callback", response_model=OAuthCallbackResponse)
async def microsoft_callback(code: str = "", db: AsyncSession = Depends(get_db)):
    """Handle Microsoft OAuth callback: exchange code → profile → match/create user → JWT."""
    if not code:
        raise HTTPException(status_code=400, detail="缺少授权码")

    ms = settings.auth.microsoft
    token_url = f"https://login.microsoftonline.com/{ms.tenant_id}/oauth2/v2.0/token"

    try:
        token_data = await _exchange_code_for_token(
            token_url, code, ms.client_id, ms.client_secret, ms.redirect_uri
        )
        access_token = token_data["access_token"]
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"获取 access_token 失败: {exc}")

    try:
        profile = await _fetch_user_profile(
            "https://graph.microsoft.com/v1.0/me", access_token
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"获取用户信息失败: {exc}")

    email = profile.get("mail") or profile.get("userPrincipalName", "")
    external_id = profile.get("id", "")
    display_name = profile.get("displayName")

    if not email:
        raise HTTPException(status_code=400, detail="无法获取用户邮箱")

    user, is_new = await _match_or_create_user(
        db, external_id, email, display_name, "microsoft"
    )
    jwt_token = create_access_token(data={"sub": str(user.id)})
    return OAuthCallbackResponse(access_token=jwt_token, is_new_user=is_new)
```

注意: 在 `router.py` 文件顶部确保有 `from sqlalchemy import select` 和 `from sqlalchemy.ext.asyncio import AsyncSession` import（当前已有）。

- [ ] **Step 5: 编写测试**

```python
# backend/tests/test_oauth_providers.py
"""OAuth provider tests — Microsoft, GitHub, OIDC."""

import uuid

import httpx
import pytest

from app.main import app


@pytest.mark.asyncio
async def test_microsoft_callback_missing_code(db_session, app_client):
    """Missing code parameter returns 400."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        r = await c.get("/api/v1/auth/microsoft/callback")
        assert r.status_code == 400


@pytest.mark.asyncio
async def test_microsoft_login_returns_auth_url(db_session, app_client):
    """microsoft_login returns a valid auth URL."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        r = await c.get("/api/v1/auth/microsoft/login")
        assert r.status_code == 200
        assert "login.microsoftonline.com" in r.json()["auth_url"]


@pytest.mark.asyncio
async def test_match_or_create_user(db_session, seed_user):
    """_match_or_create_user links existing user by email."""
    from app.auth.router import _match_or_create_user

    user, is_new = await _match_or_create_user(
        db_session,
        external_id="ms-12345",
        email=seed_user.email,
        display_name="Test User",
        provider="microsoft",
    )
    assert not is_new
    assert user.external_id == f"microsoft:ms-12345"


@pytest.mark.asyncio
async def test_match_or_create_new_user(db_session):
    """_match_or_create_user creates new user for unknown email."""
    from app.auth.router import _match_or_create_user

    user, is_new = await _match_or_create_user(
        db_session,
        external_id="gh-67890",
        email=f"new-{uuid.uuid4().hex[:8]}@example.com",
        display_name="New User",
        provider="github",
    )
    assert is_new
    assert user.external_id == "github:gh-67890"
    assert user.username.startswith("new-")
```

- [ ] **Step 6: 运行测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_oauth_providers.py -v`
Expected: 4 passed

- [ ] **Step 7: Commit**

```bash
git add backend/app/auth/router.py backend/app/auth/schemas.py backend/app/core/config.py backend/config.yaml backend/tests/test_oauth_providers.py
git commit -m "feat(sp5): complete Microsoft OAuth callback and add user matching logic"
```

---

### Task 6: GitHub OAuth + OIDC 支持 + 测试

**Files:**
- Modify: `backend/app/auth/router.py`

- [ ] **Step 1: 新增 GitHub OAuth 端点**

在 `backend/app/auth/router.py` 中 `microsoft_callback` 之后添加:

```python
@router.get("/github/login")
async def github_login():
    """Redirect to GitHub OAuth login."""
    gh = settings.auth.github
    auth_url = (
        f"https://github.com/login/oauth/authorize"
        f"?client_id={gh.client_id}"
        f"&redirect_uri={gh.redirect_uri}"
        f"&scope=read:user+user:email"
    )
    return {"auth_url": auth_url, "message": "请访问 auth_url 进行 GitHub 登录"}


@router.get("/github/callback", response_model=OAuthCallbackResponse)
async def github_callback(code: str = "", db: AsyncSession = Depends(get_db)):
    """Handle GitHub OAuth callback."""
    if not code:
        raise HTTPException(status_code=400, detail="缺少授权码")

    gh = settings.auth.github
    try:
        token_data = await _exchange_code_for_token(
            "https://github.com/login/oauth/access_token",
            code, gh.client_id, gh.client_secret, gh.redirect_uri,
        )
        access_token = token_data["access_token"]
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"获取 access_token 失败: {exc}")

    try:
        profile = await _fetch_user_profile(
            "https://api.github.com/user", access_token
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"获取用户信息失败: {exc}")

    email = profile.get("email") or ""
    external_id = str(profile.get("id", ""))
    display_name = profile.get("name") or profile.get("login")

    # GitHub may not return email in profile; fetch from emails endpoint
    if not email:
        try:
            emails = await _fetch_user_profile(
                "https://api.github.com/user/emails", access_token
            )
            for e in emails:
                if e.get("primary"):
                    email = e.get("email", "")
                    break
        except Exception:
            pass

    if not email:
        raise HTTPException(status_code=400, detail="无法获取用户邮箱")

    user, is_new = await _match_or_create_user(
        db, external_id, email, display_name, "github"
    )
    jwt_token = create_access_token(data={"sub": str(user.id)})
    return OAuthCallbackResponse(access_token=jwt_token, is_new_user=is_new)
```

- [ ] **Step 2: 新增通用 OIDC 端点**

```python
@router.get("/oidc/login")
async def oidc_login():
    """Redirect to generic OIDC provider login."""
    oidc = settings.auth.oidc
    if not oidc.authorization_endpoint:
        raise HTTPException(status_code=400, detail="OIDC 未配置")

    auth_url = (
        f"{oidc.authorization_endpoint}"
        f"?client_id={oidc.client_id}"
        f"&redirect_uri={oidc.redirect_uri}"
        f"&response_type=code"
        f"&scope=openid+profile+email"
    )
    return {"auth_url": auth_url, "message": "请访问 auth_url 进行 OIDC 登录"}


@router.get("/oidc/callback", response_model=OAuthCallbackResponse)
async def oidc_callback(code: str = "", db: AsyncSession = Depends(get_db)):
    """Handle generic OIDC callback (Okta/Auth0/Keycloak)."""
    if not code:
        raise HTTPException(status_code=400, detail="缺少授权码")

    oidc = settings.auth.oidc
    if not oidc.token_endpoint or not oidc.userinfo_endpoint:
        raise HTTPException(status_code=400, detail="OIDC 未完整配置")

    try:
        token_data = await _exchange_code_for_token(
            oidc.token_endpoint,
            code, oidc.client_id, oidc.client_secret, oidc.redirect_uri,
        )
        access_token = token_data["access_token"]
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"获取 access_token 失败: {exc}")

    try:
        profile = await _fetch_user_profile(oidc.userinfo_endpoint, access_token)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"获取用户信息失败: {exc}")

    email = profile.get("email") or ""
    external_id = profile.get("sub", "")
    display_name = profile.get("name") or profile.get("preferred_username")

    if not email:
        raise HTTPException(status_code=400, detail="无法获取用户邮箱")

    user, is_new = await _match_or_create_user(
        db, external_id, email, display_name, "oidc"
    )
    jwt_token = create_access_token(data={"sub": str(user.id)})
    return OAuthCallbackResponse(access_token=jwt_token, is_new_user=is_new)
```

- [ ] **Step 3: 在现有测试文件中追加测试**

在 `backend/tests/test_oauth_providers.py` 中追加:

```python
@pytest.mark.asyncio
async def test_github_login_returns_auth_url(db_session, app_client):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        r = await c.get("/api/v1/auth/github/login")
        assert r.status_code == 200
        assert "github.com" in r.json()["auth_url"]


@pytest.mark.asyncio
async def test_oidc_login_unconfigured(db_session, app_client):
    """OIDC login without config returns 400."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        r = await c.get("/api/v1/auth/oidc/login")
        assert r.status_code == 400
```

- [ ] **Step 4: 运行测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_oauth_providers.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add backend/app/auth/router.py backend/tests/test_oauth_providers.py
git commit -m "feat(sp5): add GitHub OAuth and generic OIDC provider support"
```

---

### Task 7: 前端富文本编辑器组件 (Tiptap)

**Files:**
- Create: `frontend/src/components/RichTextEditor.jsx`

- [ ] **Step 1: 安装 Tiptap 依赖**

```bash
cd /Users/woyin/Documents/DevelopmentRepository/RDTools/frontend && npm install @tiptap/react @tiptap/starter-kit @tiptap/extension-mention @tiptap/extension-placeholder @tiptap/extension-code-block-lowlight @tiptap/extension-image @tiptap/extension-table @tiptap/extension-table-row @tiptap/extension-table-cell @tiptap/extension-table-header @tiptap/extension-link lowlight
```

- [ ] **Step 2: 创建 RichTextEditor 组件**

```jsx
// frontend/src/components/RichTextEditor.jsx
import { useEditor, EditorContent, BubbleMenu } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import Placeholder from '@tiptap/extension-placeholder';
import CodeBlockLowlight from '@tiptap/extension-code-block-lowlight';
import Image from '@tiptap/extension-image';
import Table from '@tiptap/extension-table';
import TableRow from '@tiptap/extension-table-row';
import TableCell from '@tiptap/extension-table-cell';
import TableHeader from '@tiptap/extension-table-header';
import Link from '@tiptap/extension-link';
import Mention from '@tiptap/extension-mention';
import { common, createLowlight } from 'lowlight';

const lowlight = createLowlight(common);

export default function RichTextEditor({ content, onChange, placeholder, onMentionSearch }) {
  const editor = useEditor({
    extensions: [
      StarterKit.configure({
        codeBlock: false, // replaced by CodeBlockLowlight
      }),
      Placeholder.configure({ placeholder: placeholder || '开始编写...' }),
      CodeBlockLowlight.configure({ lowlight }),
      Image.configure({ inline: true }),
      Table.configure({ resizable: true }),
      TableRow,
      TableCell,
      TableHeader,
      Link.configure({ openOnClick: false }),
      Mention.configure({
        HTMLAttributes: { class: 'mention-tag' },
        suggestion: onMentionSearch ? {
          items: ({ query }) => onMentionSearch(query),
          render: () => {
            // Simplified mention dropdown — see MentionList component in Task 8
            let component = null;
            return {
              onStart: (props) => { component = props; },
              onUpdate: (props) => { component = props; },
              onKeyDown: ({ event }) => {
                if (event.key === 'Enter' && component && component.items.length > 0) {
                  component.command(component.items[0]);
                  return true;
                }
                return false;
              },
              onExit: () => { component = null; },
            };
          },
        } : undefined,
      }),
    ],
    content: content || '',
    editorProps: {
      attributes: { class: 'prose prose-sm max-w-none focus:outline-none min-h-[120px] p-3' },
      handlePaste: (view, event) => {
        // Handle image paste
        const items = event.clipboardData?.items;
        if (items) {
          for (const item of items) {
            if (item.type.startsWith('image/')) {
              event.preventDefault();
              const file = item.getAsFile();
              if (file && onImagePaste) {
                onImagePaste(file);
              }
              return true;
            }
          }
        }
        return false;
      },
    },
    onUpdate: ({ editor }) => {
      if (onChange) {
        onChange(editor.storage.markdown?.getMarkdown?.() || editor.getHTML());
      }
    },
  });

  if (!editor) return null;

  return (
    <div className="border border-gray-300 rounded-lg overflow-hidden">
      {/* Toolbar */}
      <div className="flex flex-wrap gap-1 p-2 border-b border-gray-200 bg-gray-50">
        <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleBold().run()}
          active={editor.isActive('bold')} title="粗体">B</ToolbarButton>
        <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleItalic().run()}
          active={editor.isActive('italic')} title="斜体"><em>I</em></ToolbarButton>
        <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleStrike().run()}
          active={editor.isActive('strike')} title="删除线"><s>S</s></ToolbarButton>
        <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleCode().run()}
          active={editor.isActive('code')} title="代码">&lt;/&gt;</ToolbarButton>
        <span className="border-l border-gray-300 mx-1" />
        <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}
          active={editor.isActive('heading', { level: 2 })} title="标题 2">H2</ToolbarButton>
        <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleHeading({ level: 3 }).run()}
          active={editor.isActive('heading', { level: 3 })} title="标题 3">H3</ToolbarButton>
        <span className="border-l border-gray-300 mx-1" />
        <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleBulletList().run()}
          active={editor.isActive('bulletList')} title="无序列表">&#8226;</ToolbarButton>
        <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleOrderedList().run()}
          active={editor.isActive('orderedList')} title="有序列表">1.</ToolbarButton>
        <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleCodeBlock().run()}
          active={editor.isActive('codeBlock')} title="代码块">{'{}'}</ToolbarButton>
        <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleBlockquote().run()}
          active={editor.isActive('blockquote')} title="引用">&ldquo;</ToolbarButton>
        <span className="border-l border-gray-300 mx-1" />
        <ToolbarButton editor={editor} action={() => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}
          title="插入表格">T</ToolbarButton>
        <ToolbarButton editor={editor} action={() => {
          const url = window.prompt('输入链接地址:');
          if (url) editor.chain().focus().setLink({ href: url }).run();
        }} active={editor.isActive('link')} title="链接">🔗</ToolbarButton>
      </div>

      <BubbleMenu editor={editor} tippyOptions={{ duration: 100 }}>
        <div className="flex gap-1 bg-white border rounded shadow-lg p-1">
          <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleBold().run()}
            active={editor.isActive('bold')}>B</ToolbarButton>
          <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleItalic().run()}
            active={editor.isActive('italic')}><em>I</em></ToolbarButton>
          <ToolbarButton editor={editor} action={() => editor.chain().focus().toggleCode().run()}
            active={editor.isActive('code')}>&lt;/&gt;</ToolbarButton>
        </div>
      </BubbleMenu>

      <EditorContent editor={editor} />
    </div>
  );
}

function ToolbarButton({ editor, action, active, title, children }) {
  return (
    <button
      type="button"
      onClick={action}
      title={title}
      className={`px-2 py-1 rounded text-sm font-medium transition-colors ${
        active ? 'bg-blue-100 text-blue-700' : 'hover:bg-gray-200 text-gray-600'
      }`}
    >
      {children}
    </button>
  );
}
```

- [ ] **Step 3: Commit**

```bash
git add frontend/package.json frontend/package-lock.json frontend/src/components/RichTextEditor.jsx
git commit -m "feat(sp5): add Tiptap rich text editor component with toolbar and extensions"
```

---

### Task 8: 前端 @提及 + 文件上传 UI

**Files:**
- Create: `frontend/src/components/MentionList.jsx`
- Create: `frontend/src/components/FileUploader.jsx`

- [ ] **Step 1: 创建 MentionList 组件**

```jsx
// frontend/src/components/MentionList.jsx
import { useState, useEffect, useRef } from 'react';
import { teamsApi } from '../api/client';

/**
 * Mention suggestion dropdown — used with Tiptap Mention extension.
 * Renders as a popup list of matching users when @ is typed.
 */
export default function MentionList({ query, command, projectId }) {
  const [users, setUsers] = useState([]);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const listRef = useRef(null);

  useEffect(() => {
    const fetchUsers = async () => {
      try {
        const res = await teamsApi.listUsers();
        const all = res.data || [];
        const filtered = all.filter(u =>
          u.full_name?.toLowerCase().includes(query.toLowerCase()) ||
          u.username?.toLowerCase().includes(query.toLowerCase())
        ).slice(0, 8);
        setUsers(filtered);
        setSelectedIndex(0);
      } catch {
        setUsers([]);
      }
    };
    fetchUsers();
  }, [query]);

  const selectItem = (index) => {
    const user = users[index];
    if (user) {
      command({ id: user.id, label: user.full_name || user.username });
    }
  };

  const handleKeyDown = (event) => {
    if (event.key === 'ArrowUp') {
      setSelectedIndex((selectedIndex - 1 + users.length) % users.length);
      return true;
    }
    if (event.key === 'ArrowDown') {
      setSelectedIndex((selectedIndex + 1) % users.length);
      return true;
    }
    if (event.key === 'Enter') {
      selectItem(selectedIndex);
      return true;
    }
    return false;
  };

  if (users.length === 0) return null;

  return (
    <div
      ref={listRef}
      className="absolute z-50 bg-white border border-gray-200 rounded-lg shadow-lg max-h-60 overflow-auto"
    >
      {users.map((user, index) => (
        <button
          key={user.id}
          type="button"
          onClick={() => selectItem(index)}
          className={`w-full px-3 py-2 text-left text-sm flex items-center gap-2 ${
            index === selectedIndex ? 'bg-blue-50 text-blue-700' : 'hover:bg-gray-50'
          }`}
        >
          <span className="font-medium">{user.full_name || user.username}</span>
          <span className="text-gray-400 text-xs">@{user.username}</span>
        </button>
      ))}
    </div>
  );
}
```

- [ ] **Step 2: 创建 FileUploader 组件**

```jsx
// frontend/src/components/FileUploader.jsx
import { useState, useRef, useCallback } from 'react';
import api from '../api/client';

/**
 * File upload component with drag-and-drop + paste image support.
 */
export default function FileUploader({ entityType, entityId, onUploaded }) {
  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [attachments, setAttachments] = useState([]);
  const fileInputRef = useRef(null);

  const uploadFile = async (file) => {
    setUploading(true);
    try {
      const formData = new FormData();
      formData.append('file', file);
      const res = await api.post('/attachments/upload', formData, {
        params: { entity_type: entityType, entity_id: entityId },
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      const newAttachment = res.data;
      setAttachments((prev) => [...prev, newAttachment]);
      if (onUploaded) onUploaded(newAttachment);
    } catch (err) {
      console.error('Upload failed:', err);
    } finally {
      setUploading(false);
    }
  };

  const handleDrop = useCallback((e) => {
    e.preventDefault();
    setDragOver(false);
    const files = e.dataTransfer?.files;
    if (files) {
      Array.from(files).forEach(uploadFile);
    }
  }, [entityType, entityId]);

  const handleDragOver = (e) => {
    e.preventDefault();
    setDragOver(true);
  };

  const handleDragLeave = () => setDragOver(false);

  const handleFileInput = (e) => {
    const files = e.target.files;
    if (files) {
      Array.from(files).forEach(uploadFile);
    }
    e.target.value = '';
  };

  const handlePaste = useCallback((e) => {
    const items = e.clipboardData?.items;
    if (items) {
      for (const item of items) {
        if (item.type.startsWith('image/')) {
          e.preventDefault();
          const file = item.getAsFile();
          if (file) uploadFile(file);
          return;
        }
      }
    }
  }, [entityType, entityId]);

  const deleteAttachment = async (id) => {
    try {
      await api.delete(`/attachments/${id}`);
      setAttachments((prev) => prev.filter((a) => a.id !== id));
    } catch (err) {
      console.error('Delete failed:', err);
    }
  };

  const formatSize = (bytes) => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1048576) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / 1048576).toFixed(1)} MB`;
  };

  return (
    <div
      onDrop={handleDrop}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onPaste={handlePaste}
      className={`border-2 border-dashed rounded-lg p-4 transition-colors ${
        dragOver ? 'border-blue-400 bg-blue-50' : 'border-gray-300'
      }`}
    >
      <div className="text-center text-sm text-gray-500">
        <p>拖拽文件到此处，或</p>
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          disabled={uploading}
          className="mt-1 px-3 py-1 text-sm bg-blue-500 text-white rounded hover:bg-blue-600 disabled:opacity-50"
        >
          {uploading ? '上传中...' : '选择文件'}
        </button>
        <p className="text-xs text-gray-400 mt-1">支持图片、PDF、Office 文档，最大 25MB</p>
      </div>
      <input
        ref={fileInputRef}
        type="file"
        multiple
        onChange={handleFileInput}
        className="hidden"
      />

      {attachments.length > 0 && (
        <div className="mt-3 space-y-2">
          {attachments.map((att) => (
            <div key={att.id} className="flex items-center justify-between text-sm bg-gray-50 rounded px-3 py-2">
              <span className="truncate">{att.filename}</span>
              <span className="text-gray-400 text-xs ml-2">{formatSize(att.file_size)}</span>
              <button
                type="button"
                onClick={() => deleteAttachment(att.id)}
                className="ml-2 text-red-400 hover:text-red-600"
              >
                ✕
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 3: Commit**

```bash
git add frontend/src/components/MentionList.jsx frontend/src/components/FileUploader.jsx
git commit -m "feat(sp5): add mention list and file uploader components"
```

---

### Task 9: 前端通知偏好 + 审计日志页面

**Files:**
- Create: `frontend/src/components/NotificationPreferences.jsx`
- Create: `frontend/src/components/AuditLogViewer.jsx`
- Create: `frontend/src/pages/AdminAuditLogs.jsx`
- Modify: `frontend/src/api/client.js`
- Modify: `frontend/src/App.jsx`

- [ ] **Step 1: 扩展 API client**

在 `frontend/src/api/client.js` 中新增:

```javascript
export const attachmentsApi = {
  upload: (formData, entityType, entityId) =>
    api.post('/attachments/upload', formData, {
      params: { entity_type: entityType, entity_id: entityId },
      headers: { 'Content-Type': 'multipart/form-data' },
    }),
  download: (id) => api.get(`/attachments/download/${id}`, { responseType: 'blob' }),
  delete: (id) => api.delete(`/attachments/${id}`),
  list: (entityType, entityId) =>
    api.get('/attachments/list', { params: { entity_type: entityType, entity_id: entityId } }),
};

export const notificationPreferencesApi = {
  list: (projectId) => api.get('/notification-preferences/', { params: { project_id: projectId } }),
  create: (data) => api.post('/notification-preferences/', data),
  update: (id, data) => api.put(`/notification-preferences/${id}`, data),
  delete: (id) => api.delete(`/notification-preferences/${id}`),
};

export const auditLogsApi = {
  list: (params = {}) => api.get('/admin/audit-logs/', { params }),
};

export const oauthApi = {
  microsoftLogin: () => api.get('/auth/microsoft/login'),
  githubLogin: () => api.get('/auth/github/login'),
  oidcLogin: () => api.get('/auth/oidc/login'),
};
```

- [ ] **Step 2: 创建 NotificationPreferences 组件**

```jsx
// frontend/src/components/NotificationPreferences.jsx
import { useState, useEffect } from 'react';
import { notificationPreferencesApi } from '../api/client';

const EVENT_TYPES = [
  { value: 'work_item.assigned', label: '工作项指派给我' },
  { value: 'work_item.status_changed', label: '工作项状态变更' },
  { value: 'work_item.commented', label: '工作项有新评论' },
  { value: 'work_item.mentioned', label: '我在评论中被 @提及' },
  { value: 'release.created', label: '新发布创建' },
  { value: 'sprint.started', label: '冲刺开始' },
  { value: 'sprint.ended', label: '冲刺结束' },
  { value: 'approval.requested', label: '审批请求' },
];

const CHANNEL_OPTIONS = [
  { value: 'in_app', label: '站内通知' },
  { value: 'email', label: '邮件' },
  { value: 'webhook', label: 'Webhook' },
  { value: 'slack', label: 'Slack' },
];

export default function NotificationPreferences({ projectId }) {
  const [prefs, setPrefs] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    loadPrefs();
  }, [projectId]);

  const loadPrefs = async () => {
    try {
      const res = await notificationPreferencesApi.list(projectId);
      setPrefs(res.data || []);
    } catch {
      setPrefs([]);
    } finally {
      setLoading(false);
    }
  };

  const togglePref = async (prefId, enabled) => {
    try {
      await notificationPreferencesApi.update(prefId, { enabled: !enabled });
      setPrefs((prev) => prev.map((p) => (p.id === prefId ? { ...p, enabled: !enabled } : p)));
    } catch (err) {
      console.error('Update failed:', err);
    }
  };

  const createDefaultPrefs = async () => {
    for (const eventType of EVENT_TYPES) {
      try {
        await notificationPreferencesApi.create({
          event_type: eventType.value,
          channels: ['in_app'],
          project_id: projectId,
        });
      } catch {
        // Skip duplicates
      }
    }
    await loadPrefs();
  };

  if (loading) return <p className="text-gray-500 text-sm">加载中...</p>;

  return (
    <div className="space-y-3">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-medium">通知偏好</h3>
        <button
          type="button"
          onClick={createDefaultPrefs}
          className="px-3 py-1 text-sm bg-blue-500 text-white rounded hover:bg-blue-600"
        >
          初始化默认规则
        </button>
      </div>

      {prefs.length === 0 ? (
        <p className="text-gray-400 text-sm">尚未配置通知偏好。点击"初始化默认规则"快速开始。</p>
      ) : (
        <div className="space-y-2">
          {prefs.map((pref) => (
            <div key={pref.id} className="flex items-center justify-between p-3 bg-gray-50 rounded-lg">
              <div>
                <span className="font-medium text-sm">{pref.event_type}</span>
                {pref.channels && (
                  <span className="text-xs text-gray-400 ml-2">
                    [{pref.channels.join(', ')}]
                  </span>
                )}
              </div>
              <label className="flex items-center">
                <input
                  type="checkbox"
                  checked={pref.enabled}
                  onChange={() => togglePref(pref.id, pref.enabled)}
                  className="mr-2"
                />
                <span className="text-sm">{pref.enabled ? '已启用' : '已禁用'}</span>
              </label>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 3: 创建 AuditLogViewer 组件**

```jsx
// frontend/src/components/AuditLogViewer.jsx
import { useState, useEffect } from 'react';
import { auditLogsApi } from '../api/client';

export default function AuditLogViewer() {
  const [logs, setLogs] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [filters, setFilters] = useState({ entity_type: '', action: '' });

  useEffect(() => {
    loadLogs();
  }, [page, filters]);

  const loadLogs = async () => {
    setLoading(true);
    try {
      const params = { page, page_size: 20, ...filters };
      Object.keys(params).forEach((k) => params[k] === '' && delete params[k]);
      const res = await auditLogsApi.list(params);
      setLogs(res.data.items || []);
      setTotal(res.data.total);
    } catch {
      setLogs([]);
    } finally {
      setLoading(false);
    }
  };

  const totalPages = Math.ceil(total / 20);

  return (
    <div className="space-y-4">
      {/* Filters */}
      <div className="flex gap-3 items-end">
        <div>
          <label className="block text-sm text-gray-600 mb-1">实体类型</label>
          <input
            type="text"
            value={filters.entity_type}
            onChange={(e) => setFilters({ ...filters, entity_type: e.target.value })}
            placeholder="work_item, user..."
            className="border rounded px-2 py-1 text-sm"
          />
        </div>
        <div>
          <label className="block text-sm text-gray-600 mb-1">操作</label>
          <input
            type="text"
            value={filters.action}
            onChange={(e) => setFilters({ ...filters, action: e.target.value })}
            placeholder="create, update, delete..."
            className="border rounded px-2 py-1 text-sm"
          />
        </div>
        <button
          type="button"
          onClick={() => { setFilters({ entity_type: '', action: '' }); setPage(1); }}
          className="px-3 py-1 text-sm bg-gray-200 rounded hover:bg-gray-300"
        >
          重置
        </button>
      </div>

      {/* Table */}
      {loading ? (
        <p className="text-gray-500 text-sm">加载中...</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b bg-gray-50">
                <th className="text-left p-2">时间</th>
                <th className="text-left p-2">用户 ID</th>
                <th className="text-left p-2">操作</th>
                <th className="text-left p-2">实体类型</th>
                <th className="text-left p-2">实体 ID</th>
                <th className="text-left p-2">IP</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((log) => (
                <tr key={log.id} className="border-b hover:bg-gray-50">
                  <td className="p-2 text-gray-600">{new Date(log.created_at).toLocaleString()}</td>
                  <td className="p-2 font-mono text-xs">{log.user_id?.slice(0, 8) || '-'}</td>
                  <td className="p-2">
                    <span className={`px-2 py-0.5 rounded text-xs font-medium ${
                      log.action === 'create' ? 'bg-green-100 text-green-700' :
                      log.action === 'delete' ? 'bg-red-100 text-red-700' :
                      'bg-blue-100 text-blue-700'
                    }`}>
                      {log.action}
                    </span>
                  </td>
                  <td className="p-2">{log.entity_type}</td>
                  <td className="p-2 font-mono text-xs">{log.entity_id?.slice(0, 8) || '-'}</td>
                  <td className="p-2 text-gray-400 text-xs">{log.ip_address || '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex gap-2 items-center justify-center">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => setPage(page - 1)}
            className="px-3 py-1 text-sm bg-gray-200 rounded disabled:opacity-50"
          >
            上一页
          </button>
          <span className="text-sm text-gray-600">{page} / {totalPages} (共 {total} 条)</span>
          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => setPage(page + 1)}
            className="px-3 py-1 text-sm bg-gray-200 rounded disabled:opacity-50"
          >
            下一页
          </button>
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 4: 创建 AdminAuditLogs 页面**

```jsx
// frontend/src/pages/AdminAuditLogs.jsx
import AuditLogViewer from '../components/AuditLogViewer';

export default function AdminAuditLogs() {
  return (
    <div className="p-6 max-w-6xl mx-auto">
      <h1 className="text-2xl font-bold mb-6">审计日志</h1>
      <p className="text-gray-500 text-sm mb-4">
        仅管理员可见。记录系统内所有关键操作，保留 90 天。
      </p>
      <AuditLogViewer />
    </div>
  );
}
```

- [ ] **Step 5: 在 App.jsx 中添加路由**

在 `frontend/src/App.jsx` 的路由区新增:

```jsx
import AdminAuditLogs from './pages/AdminAuditLogs';
// 在 Route 列表中添加:
<Route path="/admin/audit-logs" element={<AdminAuditLogs />} />
```

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/NotificationPreferences.jsx frontend/src/components/AuditLogViewer.jsx frontend/src/pages/AdminAuditLogs.jsx frontend/src/api/client.js frontend/src/App.jsx
git commit -m "feat(sp5): add notification preferences, audit log viewer, and admin page"
```

---

### Task 10: 端到端验证

- [ ] **Step 1: 运行全部后端测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/ -v`
Expected: All passed

- [ ] **Step 2: 启动后端**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m uvicorn app.main:app --reload --port 8000`

- [ ] **Step 3: 启动前端**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/frontend && npm run dev`

- [ ] **Step 4: 手动验收 spec 中的验收标准**

逐条验证以下验收标准:

1. **富文本编辑器**: 工作项描述、评论、Wiki 页面均使用 Tiptap 编辑器，支持 Markdown 快捷输入、工具栏操作、代码高亮、图片粘贴、表格插入。
2. **@提及通知**: 输入 @ 弹出成员列表，选择后以 `[@用户名](user:uuid)` 格式存储，自动创建 mention 类型 Notification。
3. **文件附件**: 支持 upload/download/delete/list，拖拽上传和粘贴图片正常工作，25MB 限制和文件类型白名单生效。
4. **通知规则自定义**: 用户可 CRUD 自己的通知偏好，支持按事件类型和渠道配置。
5. **审计日志**: 关键操作写入 audit_logs 表，管理员可通过 API 查询，默认保留 90 天。
6. **Microsoft OAuth**: 回调完整实现，exchange code → access token → profile → match/create user → JWT。
7. **GitHub OAuth**: 完整 OAuth 流程可用，包含 email fallback 处理。
8. **OIDC 支持**: 通用 OIDC 端点可配置 issuer/userinfo/token endpoint。
9. **审计日志页面**: 管理员可查看审计日志列表，支持按实体类型和操作筛选。
10. **数据库迁移**: 新增 attachments、notification_preferences、audit_logs 三张表，notifications 表新增 3 个字段。

- [ ] **Step 5: 运行全部测试确认无回归**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/ -v --tb=short`
Expected: All passed

- [ ] **Step 6: Commit 最终状态**

```bash
git commit --allow-empty -m "chore(sp5): SP5 collaboration and governance enhancement complete"
```

---

## Self-Review Checklist

**1. Spec coverage:**
- ✅ 富文本编辑器 (Tiptap) → Task 7
- ✅ @提及通知 → Task 7 (Mention extension) + Task 8 (MentionList) + Notification 模型扩展 (Task 1)
- ✅ 文件附件 (Attachment 模型 + API + 前端) → Task 1, 2, 8
- ✅ 通知规则自定义 (NotificationPreference CRUD) → Task 3, 9
- ✅ 审计日志 (AuditLog append-only + admin API) → Task 4, 9
- ✅ Microsoft OAuth 回调补全 → Task 5
- ✅ GitHub OAuth → Task 6
- ✅ OIDC 通用支持 → Task 6
- ✅ 数据库迁移 → Task 1
- ✅ 验收标准 (10条) → Task 10

**2. Placeholder scan:** 无 TBD/TODO。所有 task 有完整代码或明确模式指引。OAuth 回调包含完整 error handling。

**3. Type consistency:**
- Attachment: `file_size: Mapped[int]` → `BigInteger`；`storage_path: Mapped[str]` → `Text`
- NotificationPreference: `channels` 以 JSON Text 存储，schemas 用 `list[str]`，router 层做 JSON 序列化/反序列化
- AuditLog: 不继承 BaseModelMixin，仅有 `id` (GUID) + `created_at`，无 `updated_at`
- Notification 扩展字段: `mention_context` (String), `related_entity_type` (String), `related_entity_id` (GUID)
- 所有 UUID 类型一致使用 `uuid.UUID`，数据库层使用 `GUID()` custom type
- 迁移文件使用 `String(32)` 作为 SQLite 兼容的 GUID 列类型

**4. Architecture alignment:**
- 所有域模块遵循 `backend/app/{domain}/router.py` + `schemas.py` + 可选 `service.py` 模式
- 路由注册遵循 `app.include_router(xxx_router, prefix=API_PREFIX)` 模式
- 模型注册在 `backend/app/models/__init__.py`
- 测试遵循 `backend/tests/test_{domain}_api.py` + httpx AsyncClient 模式
- 配置遵循 Pydantic Settings + YAML + env vars 模式
- 前端 API client 遵循 `export const xxxApi = { ... }` 模式

**5. Security considerations:**
- 审计日志 API 仅限 admin 角色（`_ensure_admin` 检查）
- 文件上传有文件类型白名单 + 大小限制
- OAuth 回调完整实现 error handling（code 缺失、token 交换失败、profile 获取失败）
- 用户匹配优先 external_id，其次 email，创建时确保 username 唯一
- NotificationPreference 更新/删除验证 user_id 所有权
