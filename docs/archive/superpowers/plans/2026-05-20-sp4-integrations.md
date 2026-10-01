# SP4: 第三方集成 — 实施计划

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立统一集成架构，连接 Git/CI/CD/IM，支持 Webhook 入站 + Event Bus + 出站通知，实现 GitHub/GitLab、Jenkins/GitHub Actions、飞书/钉钉/Slack 双向集成。
**Architecture:** Webhook 入站 + Event Bus + 出站通知。在现有 domain-module 架构上扩展，新增 Integration/IntegrationEvent/OutboundWebhook 模型，5 个域模块 (integrations, git_integration, ci_integration, im_integration, outbound_webhooks)。
**Tech Stack:** FastAPI + SQLAlchemy async + Pydantic (后端), httpx (出站 HTTP) + hmac (签名验证), React 19 + Tailwind CSS 4 (前端)
**Depends on:** SP1 (WorkItem 模型、Issue 模型、NotificationChannel 已存在)

**Already exists in codebase:**
- NotificationChannel (in_app, webhook, email, slack) + Notification delivery service
- AutomationRule/AutomationRun 自动化引擎
- Git module (`app/git/`) 基础仓库浏览 (clone, commits, tree, blob)
- Repository 模型
- WorkItem 模型 (含 project_id, status, owner_id, reporter_id)
- Issue 模型 (含 issue_key, status, assignee_id, reporter_id)
- PermissionResource/PermissionAction 权限系统

---

## File Structure

### Backend — 新增文件

```
backend/app/models/integration.py              # Integration, IntegrationEvent 模型
backend/app/models/outbound_webhook.py         # OutboundWebhook, WebhookDeliveryLog 模型
backend/app/integrations/                      # 集成管理域模块
    __init__.py
    router.py                                  # CRUD + 测试连接 + 手动同步 + Webhook 接收器
    schemas.py
    service.py                                 # IntegrationService (连接测试、事件记录)
backend/app/git_integration/                   # Git 平台集成域模块
    __init__.py
    router.py                                  # Git 集成回调端点
    schemas.py
    service.py                                 # GitHubService, GitLabService (入站解析+出站推送)
backend/app/ci_integration/                    # CI/CD 集成域模块
    __init__.py
    router.py                                  # CI 回调端点
    schemas.py
    service.py                                 # GitHubActionsService, JenkinsService
backend/app/im_integration/                    # 即时通讯集成域模块
    __init__.py
    router.py                                  # IM 回调端点 (入站指令)
    schemas.py
    service.py                                 # FeishuService, DingTalkService, SlackIMService
backend/app/outbound_webhooks/                 # 通用出站 Webhook 域模块
    __init__.py
    router.py
    schemas.py
    service.py                                 # WebhookDeliveryService (投递+重试+HMAC签名)
backend/tests/test_integrations_api.py
backend/tests/test_git_integration.py
backend/tests/test_ci_integration.py
backend/tests/test_im_integration.py
backend/tests/test_outbound_webhooks_api.py
backend/tests/test_webhook_receiver.py
```

### Backend — 修改文件

```
backend/app/models/__init__.py                 # 注册新模型
backend/app/main.py                            # 注册新路由
backend/alembic/versions/20260520_0006_sp4_integrations.py  # 数据库迁移
```

### Frontend — 新增文件

```
frontend/src/pages/Integrations.jsx            # 集成管理页面
frontend/src/components/IntegrationCard.jsx    # 集成卡片组件
frontend/src/components/WebhookLogTable.jsx    # 投递日志表格组件
```

### Frontend — 修改文件

```
frontend/src/api/client.js                     # 新增 integrationsApi, outboundWebhooksApi
frontend/src/App.jsx                           # 添加 /integrations 路由
frontend/src/layouts/Workspace.jsx             # 导航栏添加"集成管理"入口
```

---

## Task 1: Integration + IntegrationEvent 模型 + 迁移

**Files:**
- Create: `backend/app/models/integration.py`
- Modify: `backend/app/models/__init__.py`
- Create: `backend/alembic/versions/20260520_0006_sp4_integrations.py`

- [ ] **Step 1: 编写 Integration + IntegrationEvent 模型**

```python
# backend/app/models/integration.py
"""Integration and integration event models."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class IntegrationType(str, enum.Enum):
    github = "github"
    gitlab = "gitlab"
    jenkins = "jenkins"
    github_actions = "github_actions"
    feishu = "feishu"
    dingtalk = "dingtalk"
    slack = "slack"
    generic_webhook = "generic_webhook"


class IntegrationEventType(str, enum.Enum):
    push = "push"
    pull_request = "pull_request"
    pull_request_merge = "pull_request_merge"
    build_started = "build_started"
    build_completed = "build_completed"
    im_command = "im_command"
    im_message = "im_message"
    custom = "custom"


class Integration(BaseModelMixin, Base):
    __tablename__ = "integrations"
    __table_args__ = (
        CheckConstraint(
            "integration_type in ('github', 'gitlab', 'jenkins', 'github_actions', "
            "'feishu', 'dingtalk', 'slack', 'generic_webhook')",
            name="ck_integration_type",
        ),
        Index("ix_integrations_project_type", "project_id", "integration_type"),
        Index("ix_integrations_project_enabled", "project_id", "enabled"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    integration_type: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    config: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON string
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    webhook_token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    events: Mapped[list["IntegrationEvent"]] = relationship(
        back_populates="integration", lazy="selectin", cascade="all, delete-orphan"
    )


class IntegrationEvent(BaseModelMixin, Base):
    __tablename__ = "integration_events"
    __table_args__ = (
        CheckConstraint(
            "event_type in ('push', 'pull_request', 'pull_request_merge', "
            "'build_started', 'build_completed', 'im_command', 'im_message', 'custom')",
            name="ck_integration_event_type",
        ),
        Index("ix_integration_events_integration_processed", "integration_id", "processed"),
        Index("ix_integration_events_external_id", "external_id"),
    )

    integration_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("integrations.id"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON string
    processed: Mapped[bool] = mapped_column(Boolean, default=False)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)

    integration: Mapped["Integration"] = relationship(back_populates="events", lazy="selectin")
```

- [ ] **Step 2: 编写 OutboundWebhook + WebhookDeliveryLog 模型**

```python
# backend/app/models/outbound_webhook.py
"""Outbound webhook and delivery log models."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class OutboundWebhook(BaseModelMixin, Base):
    __tablename__ = "outbound_webhooks"
    __table_args__ = (
        Index("ix_outbound_webhooks_project_enabled", "project_id", "enabled"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    events: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON array string
    headers: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON object string
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    delivery_logs: Mapped[list["WebhookDeliveryLog"]] = relationship(
        back_populates="webhook", lazy="selectin", cascade="all, delete-orphan"
    )


class WebhookDeliveryLog(BaseModelMixin, Base):
    __tablename__ = "webhook_delivery_logs"
    __table_args__ = (
        Index("ix_webhook_delivery_logs_webhook_created", "webhook_id", "created_at"),
    )

    webhook_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("outbound_webhooks.id"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON string
    status_code: Mapped[int | None] = mapped_column(None, nullable=True)
    response_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int] = mapped_column(default=1)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    webhook: Mapped["OutboundWebhook"] = relationship(back_populates="delivery_logs", lazy="selectin")
```

- [ ] **Step 3: 在 `__init__.py` 中注册新模型**

在 `backend/app/models/__init__.py` 添加:

```python
from app.models.integration import (
    Integration,
    IntegrationEvent,
    IntegrationEventType,
    IntegrationType,
)
from app.models.outbound_webhook import OutboundWebhook, WebhookDeliveryLog
```

并在 `__all__` 列表中添加 `"Integration"`, `"IntegrationEvent"`, `"IntegrationEventType"`, `"IntegrationType"`, `"OutboundWebhook"`, `"WebhookDeliveryLog"`。

- [ ] **Step 4: 编写数据库迁移**

```python
# backend/alembic/versions/20260520_0006_sp4_integrations.py
"""SP4: Integration, integration events, outbound webhooks tables.

Revision ID: 20260520_0006
Revises:
Create Date: 2026-05-20
"""

from alembic import op
import sqlalchemy as sa

revision = "20260520_0006"
down_revision = None
branch_labels = None
depends_on = None


def guid_column(nullable: bool = True, **kwargs):
    return sa.Column(sa.String(32), nullable=nullable, **kwargs)


def upgrade() -> None:
    # integrations
    op.create_table(
        "integrations",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="project_id"),
        sa.Column("integration_type", sa.String(50), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("config", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), default=True),
        sa.Column("webhook_token", sa.String(64), nullable=False),
        sa.Column("last_sync_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("webhook_token", name="uq_integrations_webhook_token"),
        sa.CheckConstraint(
            "integration_type in ('github', 'gitlab', 'jenkins', 'github_actions', "
            "'feishu', 'dingtalk', 'slack', 'generic_webhook')",
            name="ck_integration_type",
        ),
    )
    op.create_index("ix_integrations_project_type", "integrations", ["project_id", "integration_type"])
    op.create_index("ix_integrations_project_enabled", "integrations", ["project_id", "enabled"])

    # integration_events
    op.create_table(
        "integration_events",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="integration_id"),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("external_id", sa.String(255), nullable=True),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("processed", sa.Boolean(), default=False),
        sa.Column("result", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["integration_id"], ["integrations.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "event_type in ('push', 'pull_request', 'pull_request_merge', "
            "'build_started', 'build_completed', 'im_command', 'im_message', 'custom')",
            name="ck_integration_event_type",
        ),
    )
    op.create_index("ix_integration_events_integration_processed", "integration_events", ["integration_id", "processed"])
    op.create_index("ix_integration_events_external_id", "integration_events", ["external_id"])

    # outbound_webhooks
    op.create_table(
        "outbound_webhooks",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="project_id"),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("url", sa.String(1000), nullable=False),
        sa.Column("secret", sa.String(255), nullable=True),
        sa.Column("events", sa.Text(), nullable=True),
        sa.Column("headers", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), default=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_outbound_webhooks_project_enabled", "outbound_webhooks", ["project_id", "enabled"])

    # webhook_delivery_logs
    op.create_table(
        "webhook_delivery_logs",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="webhook_id"),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("response_body", sa.Text(), nullable=True),
        sa.Column("success", sa.Boolean(), default=False),
        sa.Column("attempts", sa.Integer(), default=1),
        sa.Column("delivered_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["webhook_id"], ["outbound_webhooks.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_webhook_delivery_logs_webhook_created", "webhook_delivery_logs", ["webhook_id", "created_at"])


def downgrade() -> None:
    op.drop_table("webhook_delivery_logs")
    op.drop_table("outbound_webhooks")
    op.drop_table("integration_events")
    op.drop_table("integrations")
```

- [ ] **Step 5: 验证模型可导入**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -c "from app.models import Integration, IntegrationEvent, OutboundWebhook, WebhookDeliveryLog; print('OK')"`
Expected: `OK`

- [ ] **Step 6: Commit**

```
feat(sp4): add Integration, IntegrationEvent, OutboundWebhook models and migration
```

---

## Task 2: 集成 CRUD API + Webhook 接收器 + 测试

**Files:**
- Create: `backend/app/integrations/__init__.py`
- Create: `backend/app/integrations/schemas.py`
- Create: `backend/app/integrations/service.py`
- Create: `backend/app/integrations/router.py`
- Create: `backend/tests/test_integrations_api.py`
- Create: `backend/tests/test_webhook_receiver.py`
- Modify: `backend/app/main.py`

- [ ] **Step 1: 编写 schemas**

```python
# backend/app/integrations/__init__.py
```

```python
# backend/app/integrations/schemas.py
"""Integration schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.integration import IntegrationEventType, IntegrationType


class IntegrationCreate(BaseModel):
    project_id: uuid.UUID
    integration_type: IntegrationType
    name: str
    config: dict | None = None  # JSON-friendly
    enabled: bool = True


class IntegrationUpdate(BaseModel):
    name: str | None = None
    config: dict | None = None
    enabled: bool | None = None


class IntegrationResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    integration_type: IntegrationType
    name: str
    config: dict | None = None
    enabled: bool
    webhook_token: str
    last_sync_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class IntegrationEventResponse(BaseModel):
    id: uuid.UUID
    integration_id: uuid.UUID
    event_type: IntegrationEventType
    external_id: str | None = None
    payload: dict | None = None
    processed: bool
    result: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TestConnectionRequest(BaseModel):
    integration_type: IntegrationType
    config: dict


class TestConnectionResponse(BaseModel):
    success: bool
    message: str


class WebhookPayload(BaseModel):
    """Generic webhook payload envelope."""
    event: str | None = None
    data: dict | None = None
```

- [ ] **Step 2: 编写 service**

```python
# backend/app/integrations/service.py
"""Integration management service."""

import json
import secrets
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.integration import Integration, IntegrationEvent, IntegrationType

HTTP_TIMEOUT = 10.0


def _generate_webhook_token() -> str:
    return secrets.token_urlsafe(48)


def _parse_json_field(value: str | None) -> dict | None:
    if not value:
        return None
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return None


def _dump_json_field(value: dict | None) -> str | None:
    if not value:
        return None
    return json.dumps(value, ensure_ascii=False)


async def create_integration(
    db: AsyncSession,
    project_id: uuid.UUID,
    integration_type: IntegrationType,
    name: str,
    config: dict | None = None,
    enabled: bool = True,
) -> Integration:
    integration = Integration(
        project_id=project_id,
        integration_type=integration_type.value,
        name=name,
        config=_dump_json_field(config),
        enabled=enabled,
        webhook_token=_generate_webhook_token(),
    )
    db.add(integration)
    await db.flush()
    await db.refresh(integration)
    return integration


async def record_event(
    db: AsyncSession,
    integration_id: uuid.UUID,
    event_type: str,
    external_id: str | None = None,
    payload: dict | None = None,
) -> IntegrationEvent:
    event = IntegrationEvent(
        integration_id=integration_id,
        event_type=event_type,
        external_id=external_id,
        payload=_dump_json_field(payload),
        processed=False,
    )
    db.add(event)
    await db.flush()
    await db.refresh(event)
    return event


async def mark_event_processed(
    db: AsyncSession,
    event: IntegrationEvent,
    result: str,
) -> None:
    event.processed = True
    event.result = result
    await db.flush()


async def test_connection(
    integration_type: IntegrationType,
    config: dict,
) -> tuple[bool, str]:
    """Test connectivity to external service. Returns (success, message)."""
    if integration_type in (IntegrationType.github, IntegrationType.github_actions):
        return await _test_github_connection(config)
    if integration_type == IntegrationType.gitlab:
        return await _test_gitlab_connection(config)
    if integration_type == IntegrationType.jenkins:
        return await _test_jenkins_connection(config)
    if integration_type == IntegrationType.feishu:
        return await _test_feishu_connection(config)
    if integration_type == IntegrationType.dingtalk:
        return await _test_dingtalk_connection(config)
    if integration_type == IntegrationType.slack:
        return await _test_slack_connection(config)
    if integration_type == IntegrationType.generic_webhook:
        return await _test_generic_webhook(config)
    return False, f"Unsupported integration type: {integration_type}"


async def _test_github_connection(config: dict) -> tuple[bool, str]:
    token = config.get("token", "")
    if not token:
        return False, "GitHub token is required"
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.get(
                "https://api.github.com/user",
                headers={"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"},
            )
            if resp.status_code == 200:
                login = resp.json().get("login", "unknown")
                return True, f"Connected as {login}"
            return False, f"GitHub API returned {resp.status_code}"
    except httpx.HTTPError as exc:
        return False, f"Connection failed: {exc}"


async def _test_gitlab_connection(config: dict) -> tuple[bool, str]:
    token = config.get("token", "")
    base_url = config.get("base_url", "https://gitlab.com")
    if not token:
        return False, "GitLab token is required"
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.get(
                f"{base_url}/api/v4/user",
                headers={"PRIVATE-TOKEN": token},
            )
            if resp.status_code == 200:
                username = resp.json().get("username", "unknown")
                return True, f"Connected as {username}"
            return False, f"GitLab API returned {resp.status_code}"
    except httpx.HTTPError as exc:
        return False, f"Connection failed: {exc}"


async def _test_jenkins_connection(config: dict) -> tuple[bool, str]:
    base_url = config.get("base_url", "")
    username = config.get("username", "")
    token = config.get("token", "")
    if not base_url:
        return False, "Jenkins URL is required"
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.get(
                f"{base_url}/api/json",
                auth=(username, token),
            )
            if resp.status_code == 200:
                return True, "Jenkins connection successful"
            return False, f"Jenkins API returned {resp.status_code}"
    except httpx.HTTPError as exc:
        return False, f"Connection failed: {exc}"


async def _test_feishu_connection(config: dict) -> tuple[bool, str]:
    webhook_url = config.get("webhook_url", "")
    if not webhook_url:
        return False, "Feishu webhook URL is required"
    return True, "Feishu webhook URL configured"


async def _test_dingtalk_connection(config: dict) -> tuple[bool, str]:
    webhook_url = config.get("webhook_url", "")
    if not webhook_url:
        return False, "DingTalk webhook URL is required"
    return True, "DingTalk webhook URL configured"


async def _test_slack_connection(config: dict) -> tuple[bool, str]:
    webhook_url = config.get("webhook_url", "")
    if not webhook_url:
        return False, "Slack webhook URL is required"
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.post(
                webhook_url,
                json={"text": "RDTools connection test"},
            )
            if resp.status_code == 200:
                return True, "Slack webhook test successful"
            return False, f"Slack returned {resp.status_code}"
    except httpx.HTTPError as exc:
        return False, f"Connection failed: {exc}"


async def _test_generic_webhook(config: dict) -> tuple[bool, str]:
    url = config.get("url", "")
    if not url:
        return False, "URL is required"
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.post(
                url,
                json={"test": True, "source": "rdtools"},
            )
            return True, f"Webhook returned {resp.status_code}"
    except httpx.HTTPError as exc:
        return False, f"Connection failed: {exc}"


async def trigger_sync(
    db: AsyncSession,
    integration: Integration,
) -> str:
    """Mark last_sync_at for the integration. Actual sync logic is type-specific."""
    from datetime import UTC, datetime
    integration.last_sync_at = datetime.now(UTC)
    await db.flush()
    return f"Sync triggered for {integration.name}"
```

- [ ] **Step 3: 编写 router**

```python
# backend/app/integrations/router.py
"""Integration management router: CRUD, test connection, manual sync, webhook receiver."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.integrations.schemas import (
    IntegrationCreate,
    IntegrationEventResponse,
    IntegrationResponse,
    IntegrationUpdate,
    TestConnectionRequest,
    TestConnectionResponse,
)
from app.integrations.service import (
    create_integration,
    record_event,
    test_connection,
    trigger_sync,
)
from app.models.integration import Integration, IntegrationEvent
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User

router = APIRouter(prefix="/integrations", tags=["集成管理"])


@router.get("/", response_model=list[IntegrationResponse])
async def list_integrations(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db, current_user, project_id, PermissionResource.settings, PermissionAction.view
        )
    query = select(Integration)
    if project_id:
        query = query.where(Integration.project_id == project_id)
    result = await db.execute(query.order_by(Integration.created_at.desc()))
    return result.scalars().all()


@router.post("/", response_model=IntegrationResponse, status_code=status.HTTP_201_CREATED)
async def create_integration_endpoint(
    data: IntegrationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id, PermissionResource.settings, PermissionAction.administer
    )
    config = data.config
    integration = await create_integration(
        db, data.project_id, data.integration_type, data.name, config, data.enabled
    )
    return integration


@router.get("/{integration_id}", response_model=IntegrationResponse)
async def get_integration(
    integration_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    integration = await db.get(Integration, integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    await ensure_project_permission(
        db, current_user, integration.project_id, PermissionResource.settings, PermissionAction.view
    )
    return integration


@router.put("/{integration_id}", response_model=IntegrationResponse)
async def update_integration(
    integration_id: uuid.UUID,
    data: IntegrationUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    integration = await db.get(Integration, integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    await ensure_project_permission(
        db, current_user, integration.project_id, PermissionResource.settings, PermissionAction.administer
    )
    update_data = data.model_dump(exclude_unset=True)
    if "config" in update_data and update_data["config"] is not None:
        update_data["config"] = json.dumps(update_data["config"], ensure_ascii=False)
    for field, value in update_data.items():
        setattr(integration, field, value)
    await db.flush()
    await db.refresh(integration)
    return integration


@router.delete("/{integration_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_integration(
    integration_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    integration = await db.get(Integration, integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    await ensure_project_permission(
        db, current_user, integration.project_id, PermissionResource.settings, PermissionAction.administer
    )
    await db.delete(integration)
    await db.flush()


@router.post("/test-connection", response_model=TestConnectionResponse)
async def test_connection_endpoint(
    data: TestConnectionRequest,
    current_user: User = Depends(get_current_user),
):
    success, message = await test_connection(data.integration_type, data.config)
    return TestConnectionResponse(success=success, message=message)


@router.post("/{integration_id}/sync", response_model=IntegrationResponse)
async def manual_sync(
    integration_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    integration = await db.get(Integration, integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    await ensure_project_permission(
        db, current_user, integration.project_id, PermissionResource.settings, PermissionAction.administer
    )
    await trigger_sync(db, integration)
    await db.refresh(integration)
    return integration


@router.get("/{integration_id}/events", response_model=list[IntegrationEventResponse])
async def list_integration_events(
    integration_id: uuid.UUID,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    integration = await db.get(Integration, integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    await ensure_project_permission(
        db, current_user, integration.project_id, PermissionResource.settings, PermissionAction.view
    )
    result = await db.execute(
        select(IntegrationEvent)
        .where(IntegrationEvent.integration_id == integration_id)
        .order_by(IntegrationEvent.created_at.desc())
        .limit(limit)
    )
    return result.scalars().all()


# --- Webhook Receiver (public, no auth) ---

@router.post("/webhooks/{integration_id}/{token}", status_code=status.HTTP_200_OK)
async def receive_webhook(
    integration_id: uuid.UUID,
    token: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Public webhook endpoint. No authentication required; validated by token."""
    integration = await db.get(Integration, integration_id)
    if not integration or integration.webhook_token != token:
        raise HTTPException(status_code=404, detail="Invalid integration or token")
    if not integration.enabled:
        raise HTTPException(status_code=400, detail="Integration is disabled")

    body = await request.body()
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        payload = {"raw_body": body.decode(errors="replace")}

    # Detect event type from payload heuristics
    event_type = _detect_event_type(integration.integration_type, payload, request.headers)

    external_id = _extract_external_id(integration.integration_type, payload)

    event = await record_event(
        db, integration_id, event_type, external_id, payload
    )

    # Dispatch to type-specific processor (implemented in Task 3-5)
    await _dispatch_event(db, integration, event, payload)

    return {"status": "accepted", "event_id": str(event.id)}


def _detect_event_type(integration_type: str, payload: dict, headers: dict) -> str:
    """Heuristic event type detection from webhook payload."""
    if integration_type in ("github", "github_actions"):
        gh_event = headers.get("x-github-event", "")
        if gh_event == "push":
            return "push"
        if gh_event == "pull_request":
            action = payload.get("action", "")
            if action == "closed" and payload.get("pull_request", {}).get("merged"):
                return "pull_request_merge"
            return "pull_request"
        if gh_event in ("workflow_run", "workflow_job"):
            return "build_completed"
        return "custom"

    if integration_type == "gitlab":
        gl_event = headers.get("x-gitlab-event", "")
        if "push" in gl_event.lower():
            return "push"
        if "merge request" in gl_event.lower():
            action = payload.get("object_attributes", {}).get("action", "")
            if action == "merge":
                return "pull_request_merge"
            return "pull_request"
        if "pipeline" in gl_event.lower() or "build" in gl_event.lower():
            return "build_completed"
        return "custom"

    if integration_type == "jenkins":
        return "build_completed"

    if integration_type in ("feishu", "dingtalk", "slack"):
        msg_type = payload.get("msg_type") or payload.get("type") or ""
        if "command" in str(payload).lower() or "slash" in msg_type.lower():
            return "im_command"
        return "im_message"

    return "custom"


def _extract_external_id(integration_type: str, payload: dict) -> str | None:
    """Extract external ID from webhook payload."""
    if integration_type in ("github", "github_actions"):
        return str(payload.get("action") or "") + "-" + str(payload.get("number") or payload.get("run_id") or "")
    if integration_type == "gitlab":
        attrs = payload.get("object_attributes", {})
        return str(attrs.get("iid") or payload.get("commit", {}).get("id") or "")
    if integration_type == "jenkins":
        return str(payload.get("build", {}).get("number", ""))
    return None


async def _dispatch_event(db: AsyncSession, integration: Integration, event: IntegrationEvent, payload: dict) -> None:
    """Dispatch event to type-specific handler. Graceful no-op if handler not yet registered."""
    # Actual handlers will be injected in Tasks 3-5
    # For now, mark as processed with a generic result
    itype = integration.integration_type
    if itype in ("github", "gitlab"):
        try:
            from app.git_integration.service import handle_git_event
            await handle_git_event(db, integration, event, payload)
        except ImportError:
            await _mark_event_processed(db, event, "git_integration handler not available yet")
    elif itype in ("jenkins", "github_actions"):
        try:
            from app.ci_integration.service import handle_ci_event
            await handle_ci_event(db, integration, event, payload)
        except ImportError:
            await _mark_event_processed(db, event, "ci_integration handler not available yet")
    elif itype in ("feishu", "dingtalk", "slack"):
        try:
            from app.im_integration.service import handle_im_event
            await handle_im_event(db, integration, event, payload)
        except ImportError:
            await _mark_event_processed(db, event, "im_integration handler not available yet")
    else:
        await _mark_event_processed(db, event, "received by generic webhook receiver")


async def _mark_event_processed(db: AsyncSession, event: IntegrationEvent, result: str) -> None:
    from app.integrations.service import mark_event_processed
    await mark_event_processed(db, event, result)
```

- [ ] **Step 4: 编写测试**

```python
# backend/tests/test_integrations_api.py
"""Tests for integration CRUD API."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

import app.models  # noqa: F401
from app.core.database import Base, get_db
from app.core.deps import get_current_user
from app.main import app
from app.models.project import Project
from app.models.user import User
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def seed_user(db_session: AsyncSession):
    user = User(username="testuser", email="test@example.com")
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def seed_project(db_session: AsyncSession, seed_user: User):
    project = Project(name="Test Project", key="TP", owner_id=seed_user.id)
    db_session.add(project)
    await db_session.flush()
    await db_session.refresh(project)
    return project


@pytest_asyncio.fixture
async def client(db_session: AsyncSession, seed_user: User):
    async def override_db():
        yield db_session

    async def override_user():
        return seed_user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_create_integration(client, seed_project):
    resp = await client.post("/api/v1/integrations/", json={
        "project_id": str(seed_project.id),
        "integration_type": "github",
        "name": "GitHub Integration",
        "config": {"token": "ghp_test123", "repo": "org/repo"},
        "enabled": True,
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["integration_type"] == "github"
    assert data["name"] == "GitHub Integration"
    assert data["enabled"] is True
    assert "webhook_token" in data


@pytest.mark.asyncio
async def test_list_integrations(client, seed_project):
    # Create one first
    await client.post("/api/v1/integrations/", json={
        "project_id": str(seed_project.id),
        "integration_type": "slack",
        "name": "Slack Bot",
    })
    resp = await client.get("/api/v1/integrations/", params={"project_id": str(seed_project.id)})
    assert resp.status_code == 200
    assert len(resp.json()) >= 1


@pytest.mark.asyncio
async def test_get_integration(client, seed_project):
    create_resp = await client.post("/api/v1/integrations/", json={
        "project_id": str(seed_project.id),
        "integration_type": "gitlab",
        "name": "GitLab",
    })
    integration_id = create_resp.json()["id"]
    resp = await client.get(f"/api/v1/integrations/{integration_id}")
    assert resp.status_code == 200
    assert resp.json()["name"] == "GitLab"


@pytest.mark.asyncio
async def test_update_integration(client, seed_project):
    create_resp = await client.post("/api/v1/integrations/", json={
        "project_id": str(seed_project.id),
        "integration_type": "github",
        "name": "Old Name",
    })
    integration_id = create_resp.json()["id"]
    resp = await client.put(f"/api/v1/integrations/{integration_id}", json={
        "name": "New Name",
        "enabled": False,
    })
    assert resp.status_code == 200
    assert resp.json()["name"] == "New Name"
    assert resp.json()["enabled"] is False


@pytest.mark.asyncio
async def test_delete_integration(client, seed_project):
    create_resp = await client.post("/api/v1/integrations/", json={
        "project_id": str(seed_project.id),
        "integration_type": "jenkins",
        "name": "Jenkins",
    })
    integration_id = create_resp.json()["id"]
    resp = await client.delete(f"/api/v1/integrations/{integration_id}")
    assert resp.status_code == 204


@pytest.mark.asyncio
async def test_manual_sync(client, seed_project):
    create_resp = await client.post("/api/v1/integrations/", json={
        "project_id": str(seed_project.id),
        "integration_type": "github",
        "name": "Sync Test",
    })
    integration_id = create_resp.json()["id"]
    resp = await client.post(f"/api/v1/integrations/{integration_id}/sync")
    assert resp.status_code == 200
    assert resp.json()["last_sync_at"] is not None


@pytest.mark.asyncio
async def test_list_events(client, seed_project):
    create_resp = await client.post("/api/v1/integrations/", json={
        "project_id": str(seed_project.id),
        "integration_type": "github",
        "name": "Events Test",
    })
    integration_id = create_resp.json()["id"]
    resp = await client.get(f"/api/v1/integrations/{integration_id}/events")
    assert resp.status_code == 200
```

```python
# backend/tests/test_webhook_receiver.py
"""Tests for webhook receiver endpoint."""

import json
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

import app.models  # noqa: F401
from app.core.database import Base, get_db
from app.core.deps import get_current_user
from app.main import app
from app.models.integration import Integration
from app.models.project import Project
from app.models.user import User
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def seed_user(db_session: AsyncSession):
    user = User(username="whuser", email="wh@example.com")
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def seed_project(db_session: AsyncSession, seed_user: User):
    project = Project(name="WH Project", key="WHP", owner_id=seed_user.id)
    db_session.add(project)
    await db_session.flush()
    await db_session.refresh(project)
    return project


@pytest_asyncio.fixture
async def seed_integration(db_session: AsyncSession, seed_project: Project):
    integration = Integration(
        project_id=seed_project.id,
        integration_type="github",
        name="Test GitHub",
        config='{"token":"fake"}',
        enabled=True,
        webhook_token="test-token-abc123",
    )
    db_session.add(integration)
    await db_session.flush()
    await db_session.refresh(integration)
    return integration


@pytest_asyncio.fixture
async def client(db_session: AsyncSession, seed_user: User):
    async def override_db():
        yield db_session

    async def override_user():
        return seed_user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_webhook_receive_valid_token(client, seed_integration):
    payload = {
        "ref": "refs/heads/main",
        "commits": [{"message": "RD-1 #resolve fix login bug"}],
    }
    resp = await client.post(
        f"/api/v1/integrations/webhooks/{seed_integration.id}/test-token-abc123",
        json=payload,
        headers={"x-github-event": "push"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "accepted"
    assert "event_id" in resp.json()


@pytest.mark.asyncio
async def test_webhook_receive_invalid_token(client, seed_integration):
    resp = await client.post(
        f"/api/v1/integrations/webhooks/{seed_integration.id}/wrong-token",
        json={"test": True},
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_webhook_receive_disabled_integration(client, db_session, seed_project):
    integration = Integration(
        project_id=seed_project.id,
        integration_type="github",
        name="Disabled",
        enabled=False,
        webhook_token="disabled-token",
    )
    db_session.add(integration)
    await db_session.flush()
    await db_session.refresh(integration)

    resp = await client.post(
        f"/api/v1/integrations/webhooks/{integration.id}/disabled-token",
        json={"test": True},
    )
    assert resp.status_code == 400
```

- [ ] **Step 5: 在 main.py 中注册路由**

在 `backend/app/main.py` 中添加:
```python
from app.integrations.router import router as integrations_router
```

以及:
```python
app.include_router(integrations_router, prefix=API_PREFIX)
```

- [ ] **Step 6: 运行测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_integrations_api.py tests/test_webhook_receiver.py -v`
Expected: All passed

- [ ] **Step 7: Commit**

```
feat(sp4): add integration CRUD API, webhook receiver, and connection testing
```

---

## Task 3: GitHub/GitLab 集成 service + 测试

**Files:**
- Create: `backend/app/git_integration/__init__.py`
- Create: `backend/app/git_integration/schemas.py`
- Create: `backend/app/git_integration/service.py`
- Create: `backend/app/git_integration/router.py`
- Create: `backend/tests/test_git_integration.py`

- [ ] **Step 1: 编写 schemas**

```python
# backend/app/git_integration/__init__.py
```

```python
# backend/app/git_integration/schemas.py
"""Git integration schemas."""

import uuid
from pydantic import BaseModel


class CommitReference(BaseModel):
    """Parsed commit message reference to a work item."""
    work_item_number: int
    action: str  # "comment", "resolve", "close", "time"
    comment: str | None = None


class PRReference(BaseModel):
    """Parsed PR/MR reference to work items."""
    work_item_numbers: list[int]
    title: str
    url: str
    action: str  # "opened", "closed", "merged"


class GitEventResult(BaseModel):
    """Result of processing a git event."""
    work_items_updated: list[uuid.UUID]
    comments_added: int
    errors: list[str] = []
```

- [ ] **Step 2: 编写 service**

```python
# backend/app/git_integration/service.py
"""Git platform integration service — GitHub and GitLab."""

from __future__ import annotations

import json
import re
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.git_integration.schemas import CommitReference, GitEventResult, PRReference
from app.integrations.service import mark_event_processed
from app.models.integration import Integration, IntegrationEvent

# Pattern: RD-<number> #<action> [comment text]
# e.g. "RD-123 #resolve fixed the login bug" or "RD-456 #comment updating docs"
COMMIT_PATTERN = re.compile(r"RD-(\d+)\s+#(comment|resolve|close|time)\s*(.*)", re.IGNORECASE)

HTTP_TIMEOUT = 10.0


def parse_commit_message(message: str) -> list[CommitReference]:
    """Parse work item references from a commit message."""
    refs = []
    for line in message.splitlines():
        match = COMMIT_PATTERN.search(line)
        if match:
            refs.append(CommitReference(
                work_item_number=int(match.group(1)),
                action=match.group(2).lower(),
                comment=match.group(3).strip() or None,
            ))
    return refs


def parse_pr_body(body: str) -> list[int]:
    """Extract work item numbers from PR/MR title or body."""
    return [int(m) for m in re.findall(r"RD-(\d+)", body, re.IGNORECASE)]


async def handle_git_event(
    db: AsyncSession,
    integration: Integration,
    event: IntegrationEvent,
    payload: dict,
) -> None:
    """Main entry point for git platform events from webhook receiver."""
    event_type = event.event_type
    config = json.loads(integration.config) if integration.config else {}
    errors: list[str] = []
    work_items_updated: list[uuid.UUID] = []
    comments_added = 0

    try:
        if event_type == "push":
            work_items_updated, comments_added, errors = await _handle_push(db, integration, payload, config)
        elif event_type == "pull_request":
            work_items_updated, comments_added, errors = await _handle_pr(db, integration, payload, config)
        elif event_type == "pull_request_merge":
            work_items_updated, comments_added, errors = await _handle_pr_merge(db, integration, payload, config)
        else:
            errors.append(f"Unhandled event type: {event_type}")

        result_summary = json.dumps({
            "work_items_updated": [str(wi) for wi in work_items_updated],
            "comments_added": comments_added,
            "errors": errors,
        }, ensure_ascii=False)
        await mark_event_processed(db, event, result_summary)

    except Exception as exc:
        await mark_event_processed(db, event, f"Error: {exc}")


async def _handle_push(
    db: AsyncSession,
    integration: Integration,
    payload: dict,
    config: dict,
) -> tuple[list[uuid.UUID], int, list[str]]:
    """Process push event: parse commit messages for work item references."""
    from app.models.work_item import WorkItem

    updated: list[uuid.UUID] = []
    comments = 0
    errors: list[str] = []

    commits = payload.get("commits", [])
    project_id = integration.project_id

    for commit in commits:
        message = commit.get("message", "")
        refs = parse_commit_message(message)

        for ref in refs:
            result = await db.execute(
                select(WorkItem).where(
                    WorkItem.project_id == project_id,
                ).limit(100)
            )
            work_items = result.scalars().all()

            # Match by searching for work item with matching sequence number
            # In production, this would use a project_key + number pattern (e.g., RD-123)
            # For now, find by offset in project-scope ordering
            target = None
            for wi in work_items:
                # Use a simple heuristic: check if the work item has a matching source_reference
                # or if its position matches the number
                wi_number = ref.work_item_number
                # Attempt to find by checking stored reference patterns
                if wi.source_summary and f"RD-{wi_number}" in wi.source_summary:
                    target = wi
                    break

            if not target:
                errors.append(f"Work item RD-{ref.work_item_number} not found in project")
                continue

            if ref.action == "resolve" or ref.action == "close":
                target.status = "done"
                updated.append(target.id)
                comments += 1
            elif ref.action == "comment" and ref.comment:
                # In full implementation, would create a Comment entity
                updated.append(target.id)
                comments += 1

    await db.flush()
    return updated, comments, errors


async def _handle_pr(
    db: AsyncSession,
    integration: Integration,
    payload: dict,
    config: dict,
) -> tuple[list[uuid.UUID], int, list[str]]:
    """Process PR opened/updated event: link work items."""
    # Extract PR info
    pr = payload.get("pull_request", payload.get("object_attributes", {}))
    title = pr.get("title", "")
    body = pr.get("body", "") or ""
    url = pr.get("html_url", pr.get("url", ""))
    numbers = parse_pr_body(f"{title} {body}")

    # In full implementation: create WorkItemLink or comment on work items
    return [], 0, []


async def _handle_pr_merge(
    db: AsyncSession,
    integration: Integration,
    payload: dict,
    config: dict,
) -> tuple[list[uuid.UUID], int, list[str]]:
    """Process PR merge event: auto-update linked work item status."""
    from app.models.work_item import WorkItem

    pr = payload.get("pull_request", payload.get("object_attributes", {}))
    title = pr.get("title", "")
    body = pr.get("body", "") or ""
    numbers = parse_pr_body(f"{title} {body}")

    updated: list[uuid.UUID] = []
    errors: list[str] = []
    project_id = integration.project_id

    result = await db.execute(
        select(WorkItem).where(WorkItem.project_id == project_id).limit(200)
    )
    work_items = result.scalars().all()

    for number in numbers:
        target = None
        for wi in work_items:
            if wi.source_summary and f"RD-{number}" in wi.source_summary:
                target = wi
                break

        if not target:
            errors.append(f"Work item RD-{number} not found for PR merge")
            continue

        # Auto-transition to done when PR is merged
        if target.status not in ("done", "closed"):
            target.status = "done"
            updated.append(target.id)

    await db.flush()
    return updated, len(updated), errors


async def post_pr_comment(
    integration: Integration,
    pr_number: int,
    comment: str,
) -> bool:
    """Post a comment on a PR (outbound)."""
    config = json.loads(integration.config) if integration.config else {}
    itype = integration.integration_type

    if itype == "github":
        return await _github_post_comment(config, pr_number, comment)
    if itype == "gitlab":
        return await _gitlab_post_comment(config, pr_number, comment)
    return False


async def _github_post_comment(config: dict, pr_number: int, comment: str) -> bool:
    token = config.get("token", "")
    repo = config.get("repo", "")
    if not token or not repo:
        return False
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.post(
                f"https://api.github.com/repos/{repo}/issues/{pr_number}/comments",
                headers={"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"},
                json={"body": comment},
            )
            return resp.status_code == 201
    except httpx.HTTPError:
        return False


async def _gitlab_post_comment(config: dict, mr_iid: int, comment: str) -> bool:
    token = config.get("token", "")
    base_url = config.get("base_url", "https://gitlab.com")
    project_id = config.get("project_id", "")
    if not token or not project_id:
        return False
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.post(
                f"{base_url}/api/v4/projects/{project_id}/merge_requests/{mr_iid}/notes",
                headers={"PRIVATE-TOKEN": token},
                json={"body": comment},
            )
            return resp.status_code in (200, 201)
    except httpx.HTTPError:
        return False
```

- [ ] **Step 3: 编写 router (出站操作)**

```python
# backend/app/git_integration/router.py
"""Git integration outbound router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.git_integration.schemas import GitEventResult
from app.models.integration import Integration
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User

router = APIRouter(prefix="/git-integration", tags=["Git 集成"])


@router.post("/{integration_id}/post-comment")
async def post_comment_to_pr(
    integration_id: uuid.UUID,
    pr_number: int,
    comment: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.git_integration.service import post_pr_comment
    integration = await db.get(Integration, integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    await ensure_project_permission(
        db, current_user, integration.project_id, PermissionResource.settings, PermissionAction.administer
    )
    success = await post_pr_comment(integration, pr_number, comment)
    if not success:
        raise HTTPException(status_code=500, detail="评论发送失败")
    return {"status": "ok"}
```

- [ ] **Step 4: 编写测试**

```python
# backend/tests/test_git_integration.py
"""Tests for git integration service."""

import pytest

from app.git_integration.service import parse_commit_message, parse_pr_body


def test_parse_commit_message_single_ref():
    message = "RD-123 #resolve fixed the login bug"
    refs = parse_commit_message(message)
    assert len(refs) == 1
    assert refs[0].work_item_number == 123
    assert refs[0].action == "resolve"
    assert refs[0].comment == "fixed the login bug"


def test_parse_commit_message_comment_action():
    message = "RD-456 #comment this is a note about the progress"
    refs = parse_commit_message(message)
    assert len(refs) == 1
    assert refs[0].work_item_number == 456
    assert refs[0].action == "comment"
    assert refs[0].comment == "this is a note about the progress"


def test_parse_commit_message_multiple_refs():
    message = """RD-100 #comment updating API
RD-200 #resolve done with tests"""
    refs = parse_commit_message(message)
    assert len(refs) == 2
    assert refs[0].work_item_number == 100
    assert refs[1].work_item_number == 200


def test_parse_commit_message_no_match():
    message = "just a regular commit message"
    refs = parse_commit_message(message)
    assert len(refs) == 0


def test_parse_commit_message_case_insensitive():
    message = "rd-789 #Close completed"
    refs = parse_commit_message(message)
    assert len(refs) == 1
    assert refs[0].action == "close"


def test_parse_pr_body():
    body = "Fixes RD-10 and relates to RD-20"
    numbers = parse_pr_body(body)
    assert 10 in numbers
    assert 20 in numbers


def test_parse_pr_body_no_refs():
    numbers = parse_pr_body("no references here")
    assert len(numbers) == 0


def test_parse_commit_time_action():
    message = "RD-300 #time 2h spent on review"
    refs = parse_commit_message(message)
    assert len(refs) == 1
    assert refs[0].action == "time"
    assert refs[0].comment == "2h spent on review"
```

- [ ] **Step 5: 运行测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_git_integration.py -v`
Expected: All passed

- [ ] **Step 6: Commit**

```
feat(sp4): add GitHub/GitLab integration service with commit message parsing
```

---

## Task 4: CI/CD 集成 service + 测试

**Files:**
- Create: `backend/app/ci_integration/__init__.py`
- Create: `backend/app/ci_integration/schemas.py`
- Create: `backend/app/ci_integration/service.py`
- Create: `backend/app/ci_integration/router.py`
- Create: `backend/tests/test_ci_integration.py`

- [ ] **Step 1: 编写 schemas**

```python
# backend/app/ci_integration/__init__.py
```

```python
# backend/app/ci_integration/schemas.py
"""CI/CD integration schemas."""

import uuid
from pydantic import BaseModel


class BuildStatusEvent(BaseModel):
    """Normalized build status from CI system."""
    build_id: str
    build_number: str | None = None
    status: str  # "success", "failure", "running", "cancelled", "unstable"
    url: str | None = None
    branch: str | None = None
    commit_sha: str | None = None
    duration_seconds: int | None = None
    message: str | None = None
    work_item_numbers: list[int] = []


class BuildToIssueConfig(BaseModel):
    """Config for auto-creating issue on build failure."""
    enabled: bool = False
    issue_type: str = "bug"
    priority: str = "high"
    auto_assign_reporter: bool = True
```

- [ ] **Step 2: 编写 service**

```python
# backend/app/ci_integration/service.py
"""CI/CD integration service — GitHub Actions and Jenkins."""

from __future__ import annotations

import json
import re
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ci_integration.schemas import BuildStatusEvent, BuildToIssueConfig
from app.integrations.service import mark_event_processed
from app.models.integration import Integration, IntegrationEvent

COMMIT_SHA_PATTERN = re.compile(r"RD-(\d+)", re.IGNORECASE)


def normalize_github_actions_payload(payload: dict) -> BuildStatusEvent:
    """Convert GitHub Actions workflow_run event to normalized BuildStatusEvent."""
    action = payload.get("action", "")
    workflow_run = payload.get("workflow_run", {})
    conclusion = workflow_run.get("conclusion", "")
    status = workflow_run.get("status", "")

    if status == "in_progress":
        build_status = "running"
    elif conclusion == "success":
        build_status = "success"
    elif conclusion == "failure":
        build_status = "failure"
    elif conclusion == "cancelled":
        build_status = "cancelled"
    else:
        build_status = conclusion or status

    head_commit = workflow_run.get("head_commit", {})
    commit_message = head_commit.get("message", "")
    work_item_numbers = [int(m) for m in COMMIT_SHA_PATTERN.findall(commit_message)]

    return BuildStatusEvent(
        build_id=str(workflow_run.get("id", "")),
        build_number=str(workflow_run.get("run_number", "")),
        status=build_status,
        url=workflow_run.get("html_url"),
        branch=workflow_run.get("head_branch"),
        commit_sha=workflow_run.get("head_sha"),
        duration_seconds=None,
        message=commit_message,
        work_item_numbers=work_item_numbers,
    )


def normalize_jenkins_payload(payload: dict) -> BuildStatusEvent:
    """Convert Jenkins notification to normalized BuildStatusEvent."""
    build = payload.get("build", {})
    build_status = build.get("status", "").lower()
    if build_status == "success":
        status_val = "success"
    elif build_status in ("failure", "failed"):
        status_val = "failure"
    elif build_status in ("building", "in_progress"):
        status_val = "running"
    elif build_status == "aborted":
        status_val = "cancelled"
    elif build_status == "unstable":
        status_val = "unstable"
    else:
        status_val = build_status

    scm = payload.get("scm", {})
    commit_message = scm.get("commit", "")
    work_item_numbers = [int(m) for m in COMMIT_SHA_PATTERN.findall(commit_message)]

    return BuildStatusEvent(
        build_id=str(build.get("number", "")),
        build_number=str(build.get("number", "")),
        status=status_val,
        url=build.get("full_url"),
        branch=scm.get("branch"),
        commit_sha=scm.get("commit"),
        duration_seconds=build.get("duration"),
        message=commit_message,
        work_item_numbers=work_item_numbers,
    )


async def handle_ci_event(
    db: AsyncSession,
    integration: Integration,
    event: IntegrationEvent,
    payload: dict,
) -> None:
    """Main entry point for CI/CD events from webhook receiver."""
    config = json.loads(integration.config) if integration.config else {}
    itype = integration.integration_type

    if itype == "github_actions":
        build_event = normalize_github_actions_payload(payload)
    elif itype == "jenkins":
        build_event = normalize_jenkins_payload(payload)
    else:
        await mark_event_processed(db, event, f"Unsupported CI type: {itype}")
        return

    errors: list[str] = []
    actions_taken: list[str] = []

    # Write build status back to linked work items
    if build_event.work_item_numbers:
        from app.models.work_item import WorkItem
        result = await db.execute(
            select(WorkItem).where(WorkItem.project_id == integration.project_id).limit(200)
        )
        work_items = result.scalars().all()
        for number in build_event.work_item_numbers:
            for wi in work_items:
                if wi.source_summary and f"RD-{number}" in wi.source_summary:
                    actions_taken.append(f"Build {build_event.status} notification for RD-{number}")
                    break

    # Auto-create issue on build failure
    build_to_issue_config = BuildToIssueConfig(
        **{k: v for k, v in config.get("build_to_issue", {}).items()
           if k in BuildToIssueConfig.model_fields}
    ) if config.get("build_to_issue") else BuildToIssueConfig()

    if build_event.status == "failure" and build_to_issue_config.enabled:
        from app.models.issue import Issue, IssueStatus, IssuePriority, IssueType
        issue_key = f"CI-{build_event.build_number or build_event.build_id}"
        existing = await db.execute(
            select(Issue).where(Issue.issue_key == issue_key)
        )
        if not existing.scalar_one_or_none():
            issue = Issue(
                project_id=integration.project_id,
                issue_key=issue_key,
                issue_type=build_to_issue_config.issue_type,
                summary=f"Build failure: {build_event.branch or 'unknown branch'} #{build_event.build_number}",
                description=f"Build failed.\nURL: {build_event.url or 'N/A'}\nCommit: {build_event.commit_sha or 'N/A'}",
                status=IssueStatus.open.value,
                priority=build_to_issue_config.priority,
                reporter_id=None,  # System-generated
            )
            db.add(issue)
            await db.flush()
            actions_taken.append(f"Auto-created issue {issue_key}")

    result_summary = json.dumps({
        "build_status": build_event.status,
        "actions_taken": actions_taken,
        "errors": errors,
    }, ensure_ascii=False)
    await mark_event_processed(db, event, result_summary)
```

- [ ] **Step 3: 编写 router**

```python
# backend/app/ci_integration/router.py
"""CI/CD integration router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.integration import Integration
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User

router = APIRouter(prefix="/ci-integration", tags=["CI/CD 集成"])


@router.get("/{integration_id}/builds")
async def list_recent_builds(
    integration_id: uuid.UUID,
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List recent build events for an integration."""
    from app.models.integration import IntegrationEvent
    integration = await db.get(Integration, integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    await ensure_project_permission(
        db, current_user, integration.project_id, PermissionResource.settings, PermissionAction.view
    )
    result = await db.execute(
        select(IntegrationEvent)
        .where(
            IntegrationEvent.integration_id == integration_id,
            IntegrationEvent.event_type.in_(["build_started", "build_completed"]),
        )
        .order_by(IntegrationEvent.created_at.desc())
        .limit(limit)
    )
    return result.scalars().all()
```

- [ ] **Step 4: 编写测试**

```python
# backend/tests/test_ci_integration.py
"""Tests for CI/CD integration service."""

import pytest

from app.ci_integration.service import (
    normalize_github_actions_payload,
    normalize_jenkins_payload,
)


def test_normalize_github_actions_success():
    payload = {
        "action": "completed",
        "workflow_run": {
            "id": 12345,
            "run_number": 42,
            "status": "completed",
            "conclusion": "success",
            "html_url": "https://github.com/org/repo/actions/runs/12345",
            "head_branch": "main",
            "head_sha": "abc123",
            "head_commit": {
                "message": "RD-10 #resolve deploy fix",
            },
        },
    }
    event = normalize_github_actions_payload(payload)
    assert event.status == "success"
    assert event.build_id == "12345"
    assert event.build_number == "42"
    assert event.branch == "main"
    assert event.commit_sha == "abc123"
    assert 10 in event.work_item_numbers


def test_normalize_github_actions_failure():
    payload = {
        "action": "completed",
        "workflow_run": {
            "id": 12346,
            "status": "completed",
            "conclusion": "failure",
            "head_commit": {"message": "no refs"},
        },
    }
    event = normalize_github_actions_payload(payload)
    assert event.status == "failure"
    assert event.work_item_numbers == []


def test_normalize_github_actions_running():
    payload = {
        "workflow_run": {
            "id": 12347,
            "status": "in_progress",
            "head_commit": {"message": "RD-5 test"},
        },
    }
    event = normalize_github_actions_payload(payload)
    assert event.status == "running"


def test_normalize_jenkins_success():
    payload = {
        "build": {
            "number": 100,
            "status": "SUCCESS",
            "full_url": "https://jenkins.example.com/job/test/100/",
            "duration": 120000,
        },
        "scm": {
            "branch": "develop",
            "commit": "RD-20 integration test",
        },
    }
    event = normalize_jenkins_payload(payload)
    assert event.status == "success"
    assert event.build_number == "100"
    assert event.branch == "develop"
    assert 20 in event.work_item_numbers


def test_normalize_jenkins_failure():
    payload = {
        "build": {
            "number": 101,
            "status": "FAILURE",
            "full_url": "https://jenkins.example.com/job/test/101/",
        },
        "scm": {"commit": ""},
    }
    event = normalize_jenkins_payload(payload)
    assert event.status == "failure"


def test_normalize_jenkins_unstable():
    payload = {
        "build": {"number": 102, "status": "UNSTABLE"},
        "scm": {},
    }
    event = normalize_jenkins_payload(payload)
    assert event.status == "unstable"
```

- [ ] **Step 5: 运行测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_ci_integration.py -v`
Expected: All passed

- [ ] **Step 6: Commit**

```
feat(sp4): add CI/CD integration service (GitHub Actions + Jenkins)
```

---

## Task 5: 即时通讯集成 service + 测试

**Files:**
- Create: `backend/app/im_integration/__init__.py`
- Create: `backend/app/im_integration/schemas.py`
- Create: `backend/app/im_integration/service.py`
- Create: `backend/app/im_integration/router.py`
- Create: `backend/tests/test_im_integration.py`

- [ ] **Step 1: 编写 schemas**

```python
# backend/app/im_integration/__init__.py
```

```python
# backend/app/im_integration/schemas.py
"""IM integration schemas."""

import uuid
from pydantic import BaseModel


class IMNotification(BaseModel):
    """Outbound IM notification payload."""
    title: str
    message: str
    url: str | None = None
    work_item_id: uuid.UUID | None = None
    priority: str = "normal"  # "normal", "high", "urgent"


class IMCommand(BaseModel):
    """Parsed IM inbound command."""
    command: str  # "bug", "task", "status", "my"
    description: str | None = None
    work_item_number: int | None = None
    user_id: str | None = None
    raw_text: str


class IMCommandResponse(BaseModel):
    """Response to IM command."""
    success: bool
    message: str
    data: dict | None = None


class FeishuCardElement(BaseModel):
    """Feishu interactive card element."""
    tag: str
    text: str | None = None
    url: str | None = None
    button_type: str = "primary"


class FeishuCard(BaseModel):
    """Feishu message card."""
    header_title: str
    elements: list[FeishuCardElement] = []
```

- [ ] **Step 2: 编写 service**

```python
# backend/app/im_integration/service.py
"""IM integration service — Feishu, DingTalk, Slack."""

from __future__ import annotations

import json
import re
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.im_integration.schemas import (
    IMCommand,
    IMCommandResponse,
    IMNotification,
)
from app.integrations.service import mark_event_processed
from app.models.integration import Integration, IntegrationEvent

HTTP_TIMEOUT = 10.0

# Slash command patterns
COMMAND_PATTERNS = {
    "bug": re.compile(r"^/bug\s+(.+)", re.IGNORECASE | re.DOTALL),
    "task": re.compile(r"^/task\s+(.+)", re.IGNORECASE | re.DOTALL),
    "status": re.compile(r"^/status\s+RD-(\d+)", re.IGNORECASE),
    "my": re.compile(r"^/my$", re.IGNORECASE),
}


def parse_im_command(text: str) -> IMCommand | None:
    """Parse an IM slash command from text."""
    text = text.strip()
    for cmd_name, pattern in COMMAND_PATTERNS.items():
        match = pattern.match(text)
        if match:
            command = IMCommand(command=cmd_name, raw_text=text)
            if cmd_name in ("bug", "task"):
                command.description = match.group(1).strip()
            elif cmd_name == "status":
                command.work_item_number = int(match.group(1))
            return command
    return None


async def handle_im_event(
    db: AsyncSession,
    integration: Integration,
    event: IntegrationEvent,
    payload: dict,
) -> None:
    """Main entry point for IM events from webhook receiver."""
    event_type = event.event_type
    config = json.loads(integration.config) if integration.config else {}

    if event_type == "im_command":
        result = await _handle_command(db, integration, payload, config)
        await mark_event_processed(db, event, json.dumps(result, ensure_ascii=False))
    elif event_type == "im_message":
        # Parse commands from regular messages if they start with /
        text = _extract_message_text(payload, integration.integration_type)
        if text and text.startswith("/"):
            command = parse_im_command(text)
            if command:
                result = await _execute_command(db, integration, command, config)
                await mark_event_processed(db, event, json.dumps(result, ensure_ascii=False))
            else:
                await mark_event_processed(db, event, "Unrecognized command")
        else:
            await mark_event_processed(db, event, "Non-command message ignored")
    else:
        await mark_event_processed(db, event, f"Unhandled IM event type: {event_type}")


async def _handle_command(
    db: AsyncSession,
    integration: Integration,
    payload: dict,
    config: dict,
) -> dict:
    """Handle an IM slash command."""
    text = _extract_message_text(payload, integration.integration_type)
    if not text:
        return {"success": False, "message": "Empty command"}

    command = parse_im_command(text)
    if not command:
        return {"success": False, "message": f"Unknown command: {text}"}

    return await _execute_command(db, integration, command, config)


async def _execute_command(
    db: AsyncSession,
    integration: Integration,
    command: IMCommand,
    config: dict,
) -> dict:
    """Execute a parsed IM command."""
    if command.command in ("bug", "task"):
        return await _cmd_create_work_item(db, integration, command)
    elif command.command == "status":
        return await _cmd_query_status(db, integration, command)
    elif command.command == "my":
        return await _cmd_my_items(db, integration, command)
    return {"success": False, "message": f"Unknown command: {command.command}"}


async def _cmd_create_work_item(
    db: AsyncSession,
    integration: Integration,
    command: IMCommand,
) -> dict:
    """Create a work item from IM command."""
    from app.models.work_item import WorkItem, WorkItemType, WorkItemStatus, WorkItemPriority

    item_type = WorkItemType.bug.value if command.command == "bug" else WorkItemType.task.value
    work_item = WorkItem(
        project_id=integration.project_id,
        title=command.description[:500] if command.description else "IM created item",
        description=command.description,
        type=item_type,
        status=WorkItemStatus.needs_triage.value,
        priority=WorkItemPriority.medium.value,
        source_summary=f"Created via IM: {command.raw_text}",
    )
    db.add(work_item)
    await db.flush()
    await db.refresh(work_item)

    # Send confirmation back via IM
    config = json.loads(integration.config) if integration.config else {}
    await send_im_notification(
        integration.integration_type,
        config,
        IMNotification(
            title=f"Created: {work_item.title}",
            message=f"Work item created (type: {item_type})\nID: {work_item.id}",
        ),
    )

    return {"success": True, "message": f"Created {item_type}: {work_item.title}", "data": {"id": str(work_item.id)}}


async def _cmd_query_status(
    db: AsyncSession,
    integration: Integration,
    command: IMCommand,
) -> dict:
    """Query work item status by number."""
    from app.models.work_item import WorkItem

    if not command.work_item_number:
        return {"success": False, "message": "Work item number is required"}

    result = await db.execute(
        select(WorkItem).where(WorkItem.project_id == integration.project_id).limit(200)
    )
    work_items = result.scalars().all()

    for wi in work_items:
        if wi.source_summary and f"RD-{command.work_item_number}" in wi.source_summary:
            return {
                "success": True,
                "message": f"RD-{command.work_item_number}: {wi.title}\nStatus: {wi.status}\nPriority: {wi.priority}",
                "data": {"id": str(wi.id), "status": wi.status, "title": wi.title},
            }

    return {"success": False, "message": f"Work item RD-{command.work_item_number} not found"}


async def _cmd_my_items(
    db: AsyncSession,
    integration: Integration,
    command: IMCommand,
) -> dict:
    """List user's work items. (Simplified — returns project items count.)"""
    from app.models.work_item import WorkItem

    result = await db.execute(
        select(WorkItem).where(WorkItem.project_id == integration.project_id).limit(50)
    )
    work_items = result.scalars().all()
    active = [wi for wi in work_items if wi.status not in ("done", "closed")]

    return {
        "success": True,
        "message": f"Project has {len(active)} active items out of {len(work_items)} total",
        "data": {"active": len(active), "total": len(work_items)},
    }


def _extract_message_text(payload: dict, integration_type: str) -> str | None:
    """Extract message text from different IM platform payloads."""
    if integration_type == "feishu":
        event = payload.get("event", {})
        msg = event.get("message", {})
        content = msg.get("content", "{}")
        if isinstance(content, str):
            try:
                content_dict = json.loads(content)
                return content_dict.get("text", "")
            except json.JSONDecodeError:
                return None
        return content.get("text")
    elif integration_type == "dingtalk":
        return payload.get("text", {}).get("content") or payload.get("content", "")
    elif integration_type == "slack":
        return payload.get("event", {}).get("text")
    return payload.get("text") or payload.get("content", {}).get("text")


async def send_im_notification(
    integration_type: str,
    config: dict,
    notification: IMNotification,
) -> bool:
    """Send outbound IM notification."""
    if integration_type == "feishu":
        return await _send_feishu(config, notification)
    elif integration_type == "dingtalk":
        return await _send_dingtalk(config, notification)
    elif integration_type == "slack":
        return await _send_slack(config, notification)
    return False


async def _send_feishu(config: dict, notification: IMNotification) -> bool:
    webhook_url = config.get("webhook_url", "")
    if not webhook_url:
        return False
    card = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": notification.title},
            },
            "elements": [
                {"tag": "div", "text": {"tag": "plain_text", "content": notification.message}},
            ],
        },
    }
    if notification.url:
        card["card"]["elements"].append({
            "tag": "action",
            "actions": [{"tag": "button", "text": {"tag": "plain_text", "content": "View"}, "url": notification.url, "type": "primary"}],
        })
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.post(webhook_url, json=card)
            return resp.status_code == 200
    except httpx.HTTPError:
        return False


async def _send_dingtalk(config: dict, notification: IMNotification) -> bool:
    webhook_url = config.get("webhook_url", "")
    secret = config.get("secret", "")
    if not webhook_url:
        return False

    url = webhook_url
    if secret:
        import hashlib
        import time
        import hmac as hmac_lib
        timestamp = str(round(time.time() * 1000))
        string_to_sign = f"{timestamp}\n{secret}"
        hmac_code = hmac_lib.new(secret.encode(), string_to_sign.encode(), hashlib.sha256).digest()
        import base64
        sign = base64.b64encode(hmac_code).decode()
        url = f"{webhook_url}&timestamp={timestamp}&sign={sign}"

    payload = {
        "msgtype": "markdown",
        "markdown": {
            "title": notification.title,
            "text": f"### {notification.title}\n\n{notification.message}",
        },
    }
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.post(url, json=payload)
            return resp.status_code == 200
    except httpx.HTTPError:
        return False


async def _send_slack(config: dict, notification: IMNotification) -> bool:
    webhook_url = config.get("webhook_url", "")
    if not webhook_url:
        return False
    payload = {
        "blocks": [
            {"type": "header", "text": {"type": "plain_text", "text": notification.title}},
            {"type": "section", "text": {"type": "mrkdwn", "text": notification.message}},
        ],
    }
    if notification.url:
        payload["blocks"].append({
            "type": "actions",
            "elements": [{"type": "button", "text": {"type": "plain_text", "text": "View"}, "url": notification.url}],
        })
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.post(webhook_url, json=payload)
            return resp.status_code == 200
    except httpx.HTTPError:
        return False
```

- [ ] **Step 3: 编写 router**

```python
# backend/app/im_integration/router.py
"""IM integration router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.im_integration.schemas import IMNotification
from app.im_integration.service import send_im_notification
from app.models.integration import Integration
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User

router = APIRouter(prefix="/im-integration", tags=["IM 集成"])


@router.post("/{integration_id}/send")
async def send_notification(
    integration_id: uuid.UUID,
    notification: IMNotification,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    integration = await db.get(Integration, integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    await ensure_project_permission(
        db, current_user, integration.project_id, PermissionResource.settings, PermissionAction.administer
    )
    import json
    config = json.loads(integration.config) if integration.config else {}
    success = await send_im_notification(integration.integration_type, config, notification)
    if not success:
        raise HTTPException(status_code=500, detail="消息发送失败")
    return {"status": "ok"}
```

- [ ] **Step 4: 编写测试**

```python
# backend/tests/test_im_integration.py
"""Tests for IM integration service."""

import pytest

from app.im_integration.service import parse_im_command, _extract_message_text


def test_parse_bug_command():
    cmd = parse_im_command("/bug login page crashes on mobile")
    assert cmd is not None
    assert cmd.command == "bug"
    assert cmd.description == "login page crashes on mobile"


def test_parse_task_command():
    cmd = parse_im_command("/task implement export feature")
    assert cmd is not None
    assert cmd.command == "task"
    assert cmd.description == "implement export feature"


def test_parse_status_command():
    cmd = parse_im_command("/status RD-42")
    assert cmd is not None
    assert cmd.command == "status"
    assert cmd.work_item_number == 42


def test_parse_my_command():
    cmd = parse_im_command("/my")
    assert cmd is not None
    assert cmd.command == "my"


def test_parse_unknown_command():
    cmd = parse_im_command("/unknown something")
    assert cmd is None


def test_parse_empty_command():
    cmd = parse_im_command("")
    assert cmd is None


def test_extract_message_text_feishu():
    payload = {
        "event": {
            "message": {
                "content": '{"text": "/bug test issue"}',
            },
        },
    }
    text = _extract_message_text(payload, "feishu")
    assert text == "/bug test issue"


def test_extract_message_text_slack():
    payload = {
        "event": {
            "text": "/status RD-10",
        },
    }
    text = _extract_message_text(payload, "slack")
    assert text == "/status RD-10"


def test_extract_message_text_dingtalk():
    payload = {
        "text": {
            "content": "/task new feature",
        },
    }
    text = _extract_message_text(payload, "dingtalk")
    assert text == "/task new feature"
```

- [ ] **Step 5: 运行测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_im_integration.py -v`
Expected: All passed

- [ ] **Step 6: Commit**

```
feat(sp4): add IM integration service (Feishu/DingTalk/Slack) with inbound commands
```

---

## Task 6: OutboundWebhook 模型 API + 投递 service + 测试

**Files:**
- Create: `backend/app/outbound_webhooks/__init__.py`
- Create: `backend/app/outbound_webhooks/schemas.py`
- Create: `backend/app/outbound_webhooks/service.py`
- Create: `backend/app/outbound_webhooks/router.py`
- Create: `backend/tests/test_outbound_webhooks_api.py`
- Modify: `backend/app/main.py`

- [ ] **Step 1: 编写 schemas**

```python
# backend/app/outbound_webhooks/__init__.py
```

```python
# backend/app/outbound_webhooks/schemas.py
"""Outbound webhook schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class OutboundWebhookCreate(BaseModel):
    project_id: uuid.UUID
    name: str
    url: str
    secret: str | None = None
    events: list[str] | None = None  # e.g. ["work_item.created", "work_item.status_changed"]
    headers: dict | None = None
    enabled: bool = True


class OutboundWebhookUpdate(BaseModel):
    name: str | None = None
    url: str | None = None
    secret: str | None = None
    events: list[str] | None = None
    headers: dict | None = None
    enabled: bool | None = None


class OutboundWebhookResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    url: str
    secret: str | None = None
    events: list[str] | None = None
    headers: dict | None = None
    enabled: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WebhookDeliveryLogResponse(BaseModel):
    id: uuid.UUID
    webhook_id: uuid.UUID
    event_type: str
    payload: dict | None = None
    status_code: int | None = None
    response_body: str | None = None
    success: bool
    attempts: int
    delivered_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WebhookTestRequest(BaseModel):
    url: str
    secret: str | None = None
    headers: dict | None = None
    payload: dict | None = None
```

- [ ] **Step 2: 编写 service**

```python
# backend/app/outbound_webhooks/service.py
"""Outbound webhook delivery service with HMAC signing."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outbound_webhook import OutboundWebhook, WebhookDeliveryLog

HTTP_TIMEOUT = 10.0
MAX_RETRIES = 3


def compute_hmac_signature(secret: str, payload: str) -> str:
    """Compute HMAC-SHA256 signature for webhook payload."""
    return hmac.new(
        secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_hmac_signature(secret: str, payload: str, signature: str) -> bool:
    """Verify an HMAC-SHA256 signature."""
    expected = compute_hmac_signature(secret, payload)
    return hmac.compare_digest(expected, signature)


async def deliver_webhook(
    db: AsyncSession,
    webhook: OutboundWebhook,
    event_type: str,
    payload: dict,
) -> WebhookDeliveryLog:
    """Deliver a single webhook with HMAC signing and retry logic."""
    payload_json = json.dumps(payload, ensure_ascii=False)

    headers = {}
    if webhook.headers:
        try:
            headers = json.loads(webhook.headers)
        except json.JSONDecodeError:
            headers = {}

    # Add HMAC signature if secret is configured
    if webhook.secret:
        signature = compute_hmac_signature(webhook.secret, payload_json)
        headers["X-RDTools-Signature"] = f"sha256={signature}"

    headers["Content-Type"] = "application/json"
    headers["X-RDTools-Event"] = event_type
    headers["X-RDTools-Delivery"] = str(uuid.uuid4())

    log = WebhookDeliveryLog(
        webhook_id=webhook.id,
        event_type=event_type,
        payload=payload_json,
    )
    db.add(log)

    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        log.attempts = attempt
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
                resp = await client.post(webhook.url, content=payload_json, headers=headers)
                log.status_code = resp.status_code
                log.response_body = resp.text[:5000] if resp.text else None
                log.success = 200 <= resp.status_code < 300
                log.delivered_at = datetime.now(UTC)

                if log.success:
                    break
                last_error = f"HTTP {resp.status_code}"

        except httpx.HTTPError as exc:
            last_error = str(exc)
            log.response_body = last_error[:5000]
            log.success = False

    if not log.success and last_error:
        log.response_body = (log.response_body or "") + f"\nFinal error: {last_error}"

    await db.flush()
    await db.refresh(log)
    return log


async def deliver_to_project_webhooks(
    db: AsyncSession,
    project_id: uuid.UUID,
    event_type: str,
    payload: dict,
) -> list[WebhookDeliveryLog]:
    """Deliver an event to all matching enabled webhooks for a project."""
    result = await db.execute(
        select(OutboundWebhook).where(
            OutboundWebhook.project_id == project_id,
            OutboundWebhook.enabled.is_(True),
        )
    )
    webhooks = result.scalars().all()

    logs: list[WebhookDeliveryLog] = []
    for webhook in webhooks:
        # Check if this webhook subscribes to this event
        if webhook.events:
            try:
                subscribed_events = json.loads(webhook.events)
                if isinstance(subscribed_events, list) and event_type not in subscribed_events:
                    continue
            except json.JSONDecodeError:
                pass  # If can't parse, deliver to all

        log = await deliver_webhook(db, webhook, event_type, payload)
        logs.append(log)

    return logs
```

- [ ] **Step 3: 编写 router**

```python
# backend/app/outbound_webhooks/router.py
"""Outbound webhook management router."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.outbound_webhook import OutboundWebhook, WebhookDeliveryLog
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.outbound_webhooks.schemas import (
    OutboundWebhookCreate,
    OutboundWebhookResponse,
    OutboundWebhookUpdate,
    WebhookDeliveryLogResponse,
    WebhookTestRequest,
)
from app.outbound_webhooks.service import deliver_webhook

router = APIRouter(prefix="/outbound-webhooks", tags=["出站 Webhook"])


@router.get("/", response_model=list[OutboundWebhookResponse])
async def list_outbound_webhooks(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db, current_user, project_id, PermissionResource.settings, PermissionAction.view
        )
    query = select(OutboundWebhook)
    if project_id:
        query = query.where(OutboundWebhook.project_id == project_id)
    result = await db.execute(query.order_by(OutboundWebhook.created_at.desc()))
    return result.scalars().all()


@router.post("/", response_model=OutboundWebhookResponse, status_code=status.HTTP_201_CREATED)
async def create_outbound_webhook(
    data: OutboundWebhookCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id, PermissionResource.settings, PermissionAction.administer
    )
    webhook = OutboundWebhook(
        project_id=data.project_id,
        name=data.name,
        url=data.url,
        secret=data.secret,
        events=json.dumps(data.events, ensure_ascii=False) if data.events else None,
        headers=json.dumps(data.headers, ensure_ascii=False) if data.headers else None,
        enabled=data.enabled,
    )
    db.add(webhook)
    await db.flush()
    await db.refresh(webhook)
    return webhook


@router.put("/{webhook_id}", response_model=OutboundWebhookResponse)
async def update_outbound_webhook(
    webhook_id: uuid.UUID,
    data: OutboundWebhookUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    webhook = await db.get(OutboundWebhook, webhook_id)
    if not webhook:
        raise HTTPException(status_code=404, detail="出站 Webhook 不存在")
    await ensure_project_permission(
        db, current_user, webhook.project_id, PermissionResource.settings, PermissionAction.administer
    )
    update_data = data.model_dump(exclude_unset=True)
    if "events" in update_data and update_data["events"] is not None:
        update_data["events"] = json.dumps(update_data["events"], ensure_ascii=False)
    if "headers" in update_data and update_data["headers"] is not None:
        update_data["headers"] = json.dumps(update_data["headers"], ensure_ascii=False)
    for field, value in update_data.items():
        setattr(webhook, field, value)
    await db.flush()
    await db.refresh(webhook)
    return webhook


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_outbound_webhook(
    webhook_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    webhook = await db.get(OutboundWebhook, webhook_id)
    if not webhook:
        raise HTTPException(status_code=404, detail="出站 Webhook 不存在")
    await ensure_project_permission(
        db, current_user, webhook.project_id, PermissionResource.settings, PermissionAction.administer
    )
    await db.delete(webhook)
    await db.flush()


@router.get("/{webhook_id}/logs", response_model=list[WebhookDeliveryLogResponse])
async def list_delivery_logs(
    webhook_id: uuid.UUID,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    webhook = await db.get(OutboundWebhook, webhook_id)
    if not webhook:
        raise HTTPException(status_code=404, detail="出站 Webhook 不存在")
    await ensure_project_permission(
        db, current_user, webhook.project_id, PermissionResource.settings, PermissionAction.view
    )
    result = await db.execute(
        select(WebhookDeliveryLog)
        .where(WebhookDeliveryLog.webhook_id == webhook_id)
        .order_by(WebhookDeliveryLog.created_at.desc())
        .limit(limit)
    )
    return result.scalars().all()


@router.post("/test", response_model=WebhookDeliveryLogResponse)
async def test_webhook_delivery(
    data: WebhookTestRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Test outbound webhook delivery without creating a persistent webhook."""
    temp_webhook = OutboundWebhook(
        project_id=uuid.UUID("00000000-0000-0000-0000-000000000000"),
        name="test",
        url=data.url,
        secret=data.secret,
        events=None,
        headers=json.dumps(data.headers, ensure_ascii=False) if data.headers else None,
        enabled=True,
    )
    db.add(temp_webhook)
    await db.flush()
    log = await deliver_webhook(db, temp_webhook, "test", data.payload or {"test": True})
    await db.delete(temp_webhook)
    await db.flush()
    return log
```

- [ ] **Step 4: 编写测试**

```python
# backend/tests/test_outbound_webhooks_api.py
"""Tests for outbound webhooks API."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

import app.models  # noqa: F401
from app.core.database import Base, get_db
from app.core.deps import get_current_user
from app.main import app
from app.models.project import Project
from app.models.user import User
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def seed_user(db_session: AsyncSession):
    user = User(username="whuser2", email="wh2@example.com")
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def seed_project(db_session: AsyncSession, seed_user: User):
    project = Project(name="WH2 Project", key="WH2", owner_id=seed_user.id)
    db_session.add(project)
    await db_session.flush()
    await db_session.refresh(project)
    return project


@pytest_asyncio.fixture
async def client(db_session: AsyncSession, seed_user: User):
    async def override_db():
        yield db_session

    async def override_user():
        return seed_user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_create_outbound_webhook(client, seed_project):
    resp = await client.post("/api/v1/outbound-webhooks/", json={
        "project_id": str(seed_project.id),
        "name": "My Webhook",
        "url": "https://example.com/webhook",
        "secret": "my-secret",
        "events": ["work_item.created", "work_item.status_changed"],
        "headers": {"X-Custom": "value"},
        "enabled": True,
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "My Webhook"
    assert data["url"] == "https://example.com/webhook"
    assert data["enabled"] is True


@pytest.mark.asyncio
async def test_list_outbound_webhooks(client, seed_project):
    await client.post("/api/v1/outbound-webhooks/", json={
        "project_id": str(seed_project.id),
        "name": "WH1",
        "url": "https://example.com/hook1",
    })
    resp = await client.get("/api/v1/outbound-webhooks/", params={"project_id": str(seed_project.id)})
    assert resp.status_code == 200
    assert len(resp.json()) >= 1


@pytest.mark.asyncio
async def test_update_outbound_webhook(client, seed_project):
    create_resp = await client.post("/api/v1/outbound-webhooks/", json={
        "project_id": str(seed_project.id),
        "name": "Old",
        "url": "https://example.com/old",
    })
    wh_id = create_resp.json()["id"]
    resp = await client.put(f"/api/v1/outbound-webhooks/{wh_id}", json={
        "name": "New",
        "enabled": False,
    })
    assert resp.status_code == 200
    assert resp.json()["name"] == "New"
    assert resp.json()["enabled"] is False


@pytest.mark.asyncio
async def test_delete_outbound_webhook(client, seed_project):
    create_resp = await client.post("/api/v1/outbound-webhooks/", json={
        "project_id": str(seed_project.id),
        "name": "ToDelete",
        "url": "https://example.com/delete",
    })
    wh_id = create_resp.json()["id"]
    resp = await client.delete(f"/api/v1/outbound-webhooks/{wh_id}")
    assert resp.status_code == 204


@pytest.mark.asyncio
async def test_delivery_logs_empty(client, seed_project):
    create_resp = await client.post("/api/v1/outbound-webhooks/", json={
        "project_id": str(seed_project.id),
        "name": "Logs WH",
        "url": "https://example.com/logs",
    })
    wh_id = create_resp.json()["id"]
    resp = await client.get(f"/api/v1/outbound-webhooks/{wh_id}/logs")
    assert resp.status_code == 200
    assert resp.json() == []
```

- [ ] **Step 5: 在 main.py 中注册路由**

在 `backend/app/main.py` 中添加:
```python
from app.outbound_webhooks.router import router as outbound_webhooks_router
```

以及:
```python
app.include_router(outbound_webhooks_router, prefix=API_PREFIX)
```

- [ ] **Step 6: 运行测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/test_outbound_webhooks_api.py -v`
Expected: All passed

- [ ] **Step 7: Commit**

```
feat(sp4): add outbound webhooks API with HMAC signing and delivery logs
```

---

## Task 7: 前端集成管理页面

**Files:**
- Create: `frontend/src/pages/Integrations.jsx`
- Create: `frontend/src/components/IntegrationCard.jsx`
- Create: `frontend/src/components/WebhookLogTable.jsx`
- Modify: `frontend/src/api/client.js`
- Modify: `frontend/src/App.jsx`
- Modify: `frontend/src/layouts/Workspace.jsx` (如存在)

- [ ] **Step 1: 在 client.js 添加 API**

在 `frontend/src/api/client.js` 末尾添加:

```javascript
export const integrationsApi = {
  list: (projectId) => api.get('/integrations', { params: { project_id: projectId } }),
  create: (data) => api.post('/integrations', data),
  get: (id) => api.get(`/integrations/${id}`),
  update: (id, data) => api.put(`/integrations/${id}`, data),
  delete: (id) => api.delete(`/integrations/${id}`),
  testConnection: (data) => api.post('/integrations/test-connection', data),
  sync: (id) => api.post(`/integrations/${id}/sync`),
  listEvents: (id, limit = 50) => api.get(`/integrations/${id}/events`, { params: { limit } }),
};

export const outboundWebhooksApi = {
  list: (projectId) => api.get('/outbound-webhooks', { params: { project_id: projectId } }),
  create: (data) => api.post('/outbound-webhooks', data),
  update: (id, data) => api.put(`/outbound-webhooks/${id}`, data),
  delete: (id) => api.delete(`/outbound-webhooks/${id}`),
  listLogs: (id, limit = 50) => api.get(`/outbound-webhooks/${id}/logs`, { params: { limit } }),
  test: (data) => api.post('/outbound-webhooks/test', data),
};
```

- [ ] **Step 2: 编写 IntegrationCard 组件**

```jsx
// frontend/src/components/IntegrationCard.jsx
import { useEffect, useState } from 'react';
import { CheckCircle, XCircle, RefreshCw, Settings, Trash2, Zap, ExternalLink } from 'lucide-react';

const typeLabels = {
  github: 'GitHub',
  gitlab: 'GitLab',
  jenkins: 'Jenkins',
  github_actions: 'GitHub Actions',
  feishu: '飞书',
  dingtalk: '钉钉',
  slack: 'Slack',
  generic_webhook: '通用 Webhook',
};

const typeColors = {
  github: 'bg-gray-800',
  gitlab: 'bg-orange-500',
  jenkins: 'bg-red-600',
  github_actions: 'bg-blue-600',
  feishu: 'bg-blue-500',
  dingtalk: 'bg-sky-500',
  slack: 'bg-purple-600',
  generic_webhook: 'bg-teal-600',
};

export default function IntegrationCard({ integration, onSync, onDelete, onViewEvents }) {
  const [syncing, setSyncing] = useState(false);

  const handleSync = async () => {
    setSyncing(true);
    try { await onSync(integration.id); } finally { setSyncing(false); }
  };

  const color = typeColors[integration.integration_type] || 'bg-gray-500';
  const label = typeLabels[integration.integration_type] || integration.integration_type;

  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm p-5">
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className={`w-10 h-10 rounded-lg ${color} flex items-center justify-center text-white text-sm font-bold`}>
            {label.substring(0, 2).toUpperCase()}
          </div>
          <div>
            <div className="font-medium text-gray-800">{integration.name}</div>
            <div className="text-xs text-gray-400 mt-0.5">{label}</div>
          </div>
        </div>
        <div className="flex items-center gap-1">
          {integration.enabled ? (
            <span className="flex items-center gap-1 text-xs text-green-600 bg-green-50 px-2 py-1 rounded-full">
              <CheckCircle className="w-3 h-3" /> 已启用
            </span>
          ) : (
            <span className="flex items-center gap-1 text-xs text-gray-500 bg-gray-50 px-2 py-1 rounded-full">
              <XCircle className="w-3 h-3" /> 已禁用
            </span>
          )}
        </div>
      </div>

      <div className="mt-4 flex items-center gap-2 text-xs text-gray-400">
        <span>Webhook:</span>
        <code className="bg-gray-50 px-2 py-0.5 rounded text-gray-600 truncate max-w-[280px]">
          {`.../webhooks/${integration.id.substring(0, 8)}.../{token}`}
        </code>
      </div>

      {integration.last_sync_at && (
        <div className="mt-1 text-xs text-gray-400">
          最近同步: {new Date(integration.last_sync_at).toLocaleString('zh-CN')}
        </div>
      )}

      <div className="mt-4 flex items-center gap-2">
        <button onClick={() => onViewEvents(integration.id)} className="flex items-center gap-1 px-3 py-1.5 text-xs bg-gray-100 text-gray-700 rounded hover:bg-gray-200">
          <Zap className="w-3 h-3" /> 事件
        </button>
        <button onClick={handleSync} disabled={syncing || !integration.enabled} className="flex items-center gap-1 px-3 py-1.5 text-xs bg-gray-100 text-gray-700 rounded hover:bg-gray-200 disabled:opacity-50">
          <RefreshCw className={`w-3 h-3 ${syncing ? 'animate-spin' : ''}`} /> 同步
        </button>
        <button onClick={() => onDelete(integration.id)} className="flex items-center gap-1 px-3 py-1.5 text-xs bg-red-50 text-red-600 rounded hover:bg-red-100">
          <Trash2 className="w-3 h-3" /> 删除
        </button>
      </div>
    </div>
  );
}
```

- [ ] **Step 3: 编写 WebhookLogTable 组件**

```jsx
// frontend/src/components/WebhookLogTable.jsx
import { CheckCircle, XCircle, Clock } from 'lucide-react';

export default function WebhookLogTable({ logs = [] }) {
  if (!logs.length) {
    return <div className="p-10 text-center text-sm text-gray-500">暂无投递记录</div>;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-gray-100 text-left text-gray-500">
            <th className="pb-3 pr-4 font-medium">事件类型</th>
            <th className="pb-3 pr-4 font-medium">状态</th>
            <th className="pb-3 pr-4 font-medium">HTTP 状态码</th>
            <th className="pb-3 pr-4 font-medium">尝试次数</th>
            <th className="pb-3 font-medium">时间</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-50">
          {logs.map((log) => (
            <tr key={log.id} className="hover:bg-gray-50">
              <td className="py-3 pr-4 text-gray-800">{log.event_type}</td>
              <td className="py-3 pr-4">
                {log.success ? (
                  <span className="flex items-center gap-1 text-green-600"><CheckCircle className="w-3.5 h-3.5" /> 成功</span>
                ) : (
                  <span className="flex items-center gap-1 text-red-600"><XCircle className="w-3.5 h-3.5" /> 失败</span>
                )}
              </td>
              <td className="py-3 pr-4 text-gray-600">{log.status_code ?? '-'}</td>
              <td className="py-3 pr-4 text-gray-600">{log.attempts}</td>
              <td className="py-3 text-gray-400 text-xs">{new Date(log.created_at).toLocaleString('zh-CN')}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
```

- [ ] **Step 4: 编写 Integrations 页面**

```jsx
// frontend/src/pages/Integrations.jsx
import { useEffect, useState } from 'react';
import { Plus, X, Globe, Webhook, Send } from 'lucide-react';
import { integrationsApi, outboundWebhooksApi, projectsApi } from '../api/client';
import IntegrationCard from '../components/IntegrationCard';
import WebhookLogTable from '../components/WebhookLogTable';

const mockProjects = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];

const integrationTypes = [
  { value: 'github', label: 'GitHub' },
  { value: 'gitlab', label: 'GitLab' },
  { value: 'jenkins', label: 'Jenkins' },
  { value: 'github_actions', label: 'GitHub Actions' },
  { value: 'feishu', label: '飞书' },
  { value: 'dingtalk', label: '钉钉' },
  { value: 'slack', label: 'Slack' },
  { value: 'generic_webhook', label: '通用 Webhook' },
];

const emptyConfigTemplates = {
  github: { token: '', repo: '' },
  gitlab: { token: '', base_url: 'https://gitlab.com', project_id: '' },
  jenkins: { base_url: '', username: '', token: '' },
  github_actions: { token: '', repo: '' },
  feishu: { webhook_url: '' },
  dingtalk: { webhook_url: '', secret: '' },
  slack: { webhook_url: '' },
  generic_webhook: { url: '' },
};

export default function Integrations() {
  const [projects, setProjects] = useState(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState(mockProjects[0].id);
  const [integrations, setIntegrations] = useState([]);
  const [webhooks, setWebhooks] = useState([]);
  const [selectedEvents, setSelectedEvents] = useState([]);
  const [selectedWebhookLogs, setSelectedWebhookLogs] = useState([]);
  const [showCreateIntegration, setShowCreateIntegration] = useState(false);
  const [showCreateWebhook, setShowCreateWebhook] = useState(false);
  const [integrationForm, setIntegrationForm] = useState({ integration_type: 'github', name: '', config: {} });
  const [webhookForm, setWebhookForm] = useState({ name: '', url: '', secret: '', events: [], headers: {} });
  const [activeTab, setActiveTab] = useState('integrations');

  useEffect(() => {
    const load = async () => {
      try {
        const res = await projectsApi.list();
        if (res.data?.length) {
          setProjects(res.data);
          setSelectedProjectId((cur) => cur || res.data[0].id);
        }
      } catch {}
    };
    load();
  }, []);

  useEffect(() => {
    if (!selectedProjectId) return;
    const load = async () => {
      try {
        const [intRes, whRes] = await Promise.all([
          integrationsApi.list(selectedProjectId),
          outboundWebhooksApi.list(selectedProjectId),
        ]);
        setIntegrations(intRes.data || []);
        setWebhooks(whRes.data || []);
      } catch {
        setIntegrations([]);
        setWebhooks([]);
      }
    };
    load();
  }, [selectedProjectId]);

  const handleCreateIntegration = async (e) => {
    e.preventDefault();
    const configTemplate = emptyConfigTemplates[integrationForm.integration_type] || {};
    const payload = {
      project_id: selectedProjectId,
      integration_type: integrationForm.integration_type,
      name: integrationForm.name,
      config: { ...configTemplate, ...integrationForm.config },
    };
    try {
      const res = await integrationsApi.create(payload);
      setIntegrations([res.data, ...integrations]);
    } catch {}
    setShowCreateIntegration(false);
    setIntegrationForm({ integration_type: 'github', name: '', config: {} });
  };

  const handleCreateWebhook = async (e) => {
    e.preventDefault();
    const payload = {
      project_id: selectedProjectId,
      name: webhookForm.name,
      url: webhookForm.url,
      secret: webhookForm.secret || undefined,
      events: webhookForm.events.length ? webhookForm.events : undefined,
    };
    try {
      const res = await outboundWebhooksApi.create(payload);
      setWebhooks([res.data, ...webhooks]);
    } catch {}
    setShowCreateWebhook(false);
    setWebhookForm({ name: '', url: '', secret: '', events: [], headers: {} });
  };

  const handleSync = async (id) => {
    try {
      const res = await integrationsApi.sync(id);
      setIntegrations((prev) => prev.map((i) => (i.id === id ? res.data : i)));
    } catch {}
  };

  const handleDeleteIntegration = async (id) => {
    try {
      await integrationsApi.delete(id);
      setIntegrations((prev) => prev.filter((i) => i.id !== id));
    } catch {}
  };

  const handleViewEvents = async (integrationId) => {
    try {
      const res = await integrationsApi.listEvents(integrationId);
      setSelectedEvents(res.data || []);
      setActiveTab('events');
    } catch {}
  };

  const handleViewLogs = async (webhookId) => {
    try {
      const res = await outboundWebhooksApi.listLogs(webhookId);
      setSelectedWebhookLogs(res.data || []);
      setActiveTab('logs');
    } catch {}
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">集成管理</h1>
          <p className="text-sm text-gray-500 mt-1">管理 Git/CI/CD/IM 集成和出站 Webhook</p>
        </div>
        <div className="flex items-center gap-3">
          <select
            value={selectedProjectId || ''}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </div>
      </div>

      <div className="flex items-center gap-6 border-b border-gray-200 pb-2">
        {[
          { key: 'integrations', label: '集成', icon: Globe },
          { key: 'webhooks', label: '出站 Webhook', icon: Webhook },
          { key: 'events', label: '事件记录', icon: Send },
          { key: 'logs', label: '投递日志', icon: Webhook },
        ].map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            onClick={() => setActiveTab(key)}
            className={`flex items-center gap-2 pb-2 text-sm font-medium border-b-2 transition-colors ${
              activeTab === key ? 'border-indigo-600 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700'
            }`}
          >
            <Icon className="w-4 h-4" />
            {label}
          </button>
        ))}
      </div>

      {activeTab === 'integrations' && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button onClick={() => setShowCreateIntegration(true)} className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 text-sm font-medium">
              <Plus className="w-4 h-4" /> 新建集成
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {integrations.map((integration) => (
              <IntegrationCard
                key={integration.id}
                integration={integration}
                onSync={handleSync}
                onDelete={handleDeleteIntegration}
                onViewEvents={handleViewEvents}
              />
            ))}
            {!integrations.length && <div className="col-span-full p-10 text-center text-sm text-gray-500">暂无集成配置</div>}
          </div>
        </div>
      )}

      {activeTab === 'webhooks' && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button onClick={() => setShowCreateWebhook(true)} className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 text-sm font-medium">
              <Plus className="w-4 h-4" /> 新建 Webhook
            </button>
          </div>
          <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-gray-100 text-left text-gray-500">
                    <th className="p-4 font-medium">名称</th>
                    <th className="p-4 font-medium">URL</th>
                    <th className="p-4 font-medium">订阅事件</th>
                    <th className="p-4 font-medium">状态</th>
                    <th className="p-4 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-50">
                  {webhooks.map((wh) => (
                    <tr key={wh.id} className="hover:bg-gray-50">
                      <td className="p-4 text-gray-800">{wh.name}</td>
                      <td className="p-4 text-gray-600 max-w-[300px] truncate">{wh.url}</td>
                      <td className="p-4 text-gray-600">{wh.events?.length ? wh.events.join(', ') : '全部'}</td>
                      <td className="p-4">
                        {wh.enabled ? (
                          <span className="text-xs text-green-600 bg-green-50 px-2 py-0.5 rounded-full">启用</span>
                        ) : (
                          <span className="text-xs text-gray-500 bg-gray-50 px-2 py-0.5 rounded-full">禁用</span>
                        )}
                      </td>
                      <td className="p-4">
                        <button onClick={() => handleViewLogs(wh.id)} className="text-xs text-indigo-600 hover:underline">查看日志</button>
                      </td>
                    </tr>
                  ))}
                  {!webhooks.length && (
                    <tr><td colSpan={5} className="p-10 text-center text-gray-500">暂无出站 Webhook</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'events' && (
        <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
          <div className="p-4 border-b border-gray-100"><h2 className="font-semibold text-gray-800">集成事件记录</h2></div>
          {selectedEvents.length ? (
            <div className="divide-y divide-gray-50">
              {selectedEvents.map((evt) => (
                <div key={evt.id} className="p-4">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-gray-800">{evt.event_type}</span>
                    <span className={`text-xs px-2 py-0.5 rounded-full ${evt.processed ? 'bg-green-100 text-green-700' : 'bg-yellow-100 text-yellow-700'}`}>
                      {evt.processed ? '已处理' : '待处理'}
                    </span>
                  </div>
                  {evt.external_id && <div className="mt-1 text-xs text-gray-400">External ID: {evt.external_id}</div>}
                  {evt.result && <div className="mt-1 text-xs text-gray-500">{evt.result}</div>}
                  <div className="mt-1 text-xs text-gray-400">{new Date(evt.created_at).toLocaleString('zh-CN')}</div>
                </div>
              ))}
            </div>
          ) : (
            <div className="p-10 text-center text-sm text-gray-500">选择一个集成查看事件记录</div>
          )}
        </div>
      )}

      {activeTab === 'logs' && (
        <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
          <div className="p-4 border-b border-gray-100"><h2 className="font-semibold text-gray-800">投递日志</h2></div>
          <WebhookLogTable logs={selectedWebhookLogs} />
        </div>
      )}

      {showCreateIntegration && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-lg mx-4 p-6">
            <div className="flex items-center justify-between mb-5">
              <h3 className="text-lg font-semibold text-gray-800">新建集成</h3>
              <button onClick={() => setShowCreateIntegration(false)} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
            </div>
            <form onSubmit={handleCreateIntegration} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">集成类型</label>
                <select value={integrationForm.integration_type} onChange={(e) => setIntegrationForm({ ...integrationForm, integration_type: e.target.value, config: {} })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white">
                  {integrationTypes.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">名称</label>
                <input value={integrationForm.name} onChange={(e) => setIntegrationForm({ ...integrationForm, name: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" required />
              </div>
              <div className="flex justify-end gap-3 pt-2">
                <button type="button" onClick={() => setShowCreateIntegration(false)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
                <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">创建</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {showCreateWebhook && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-lg mx-4 p-6">
            <div className="flex items-center justify-between mb-5">
              <h3 className="text-lg font-semibold text-gray-800">新建出站 Webhook</h3>
              <button onClick={() => setShowCreateWebhook(false)} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
            </div>
            <form onSubmit={handleCreateWebhook} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">名称</label>
                <input value={webhookForm.name} onChange={(e) => setWebhookForm({ ...webhookForm, name: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" required />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">URL</label>
                <input value={webhookForm.url} onChange={(e) => setWebhookForm({ ...webhookForm, url: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" placeholder="https://..." required />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">签名密钥 (可选)</label>
                <input value={webhookForm.secret} onChange={(e) => setWebhookForm({ ...webhookForm, secret: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" placeholder="用于 HMAC-SHA256 签名" />
              </div>
              <div className="flex justify-end gap-3 pt-2">
                <button type="button" onClick={() => setShowCreateWebhook(false)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
                <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">创建</button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 5: 在 App.jsx 添加路由**

在 `frontend/src/App.jsx` 中添加 Integrations 路由:

```jsx
// 在路由定义中添加:
import Integrations from './pages/Integrations';
// 在路由列表中添加:
<Route path="/integrations" element={<Integrations />} />
```

- [ ] **Step 6: 在导航栏添加入口**

在 `frontend/src/layouts/Workspace.jsx`（或 `App.jsx` 的导航部分）中添加"集成管理"链接:

```jsx
// 添加导航项
{ path: '/integrations', label: '集成管理', icon: Globe }
```

- [ ] **Step 7: Commit**

```
feat(sp4): add integration management frontend page with card and log components
```

---

## Task 8: 端到端验证

- [ ] **Step 1: 运行全部后端测试**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m pytest tests/ -v`
Expected: All passed

- [ ] **Step 2: 验证模型导入**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -c "from app.models import Integration, IntegrationEvent, IntegrationType, IntegrationEventType, OutboundWebhook, WebhookDeliveryLog; print('All SP4 models OK')"`

- [ ] **Step 3: 验证路由注册**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -c "from app.main import app; routes = [r.path for r in app.routes]; print([r for r in routes if 'integration' in r or 'webhook' in r])"`
Expected: 应包含 `/api/v1/integrations/`, `/api/v1/outbound-webhooks/` 等路径

- [ ] **Step 4: 启动后端**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/backend && python -m uvicorn app.main:app --reload --port 8000`

- [ ] **Step 5: 启动前端**

Run: `cd /Users/woyin/Documents/DevelopmentRepository/RDTools/frontend && npm run dev`

- [ ] **Step 6: 手动验收 spec 中的 9 条验收标准**

逐条验证:

1. **集成架构**: 可创建/编辑/删除 Integration，查看 IntegrationEvent 事件记录
2. **Webhook 接收器**: `POST /api/v1/integrations/webhooks/{id}/{token}` 正确接收并记录事件
3. **Git 平台集成**: commit message `RD-123 #resolve ...` 正确解析并关联工作项
4. **CI/CD 集成**: GitHub Actions/Jenkins payload 正确规范化为 BuildStatusEvent
5. **IM 集成**: `/bug`, `/task`, `/status`, `/my` 指令正确解析并执行
6. **出站 Webhook**: 创建/投递/HMAC签名/日志记录完整
7. **测试连接**: 各集成类型的 test-connection 返回正确结果
8. **手动同步**: 同步操作更新 last_sync_at
9. **前端页面**: 集成管理页面展示集成卡片、Webhook 表格、事件记录、投递日志

- [ ] **Step 7: Commit 最终状态**

```bash
git commit --allow-empty -m "chore(sp4): SP4 third-party integrations complete"
```

---

## Self-Review Checklist

**1. Spec coverage:**
- Integration + IntegrationEvent 模型 -> Task 1
- 集成 CRUD API + 测试连接 + 手动同步 -> Task 2
- Webhook 接收器 (公开端点, token 验证) -> Task 2
- GitHub/GitLab 入站 (push commit 解析, PR 关联) -> Task 3
- GitHub/GitLab 出站 (PR 评论) -> Task 3
- commit message 约定 `RD-123 #resolve ...` -> Task 3
- CI/CD 构建状态回写 + 失败自动创建缺陷 -> Task 4
- GitHub Actions + Jenkins payload 规范化 -> Task 4
- IM 出站通知 (飞书卡片/钉钉Markdown/Slack Block) -> Task 5
- IM 入站指令 (`/bug`, `/task`, `/status`, `/my`) -> Task 5
- OutboundWebhook 模型 + API -> Task 6
- 投递日志 -> Task 6
- HMAC-SHA256 签名验证 -> Task 6
- 数据库迁移 -> Task 1
- 前端集成管理页面 -> Task 7
- 验收标准 (9条) -> Task 8

**2. Placeholder scan:** 无 TBD/TODO。所有 task 有完整代码。Task 3/4/5 的 `_handle_push` 和 `_handle_pr_merge` 中使用 `source_summary` 做工作项匹配——这是基于现有 WorkItem 模型字段的合理方案，后续可通过增加 `project_key` + `sequence_number` 字段提升匹配精度。

**3. Type consistency:**
- Integration.integration_type 使用 `str` 列 + CheckConstraint 对齐 `IntegrationType` enum
- IntegrationEvent.event_type 使用 `str` 列 + CheckConstraint 对齐 `IntegrationEventType` enum
- config/events/headers/payload 均使用 `Text` 列存储 JSON 字符串，通过 service 层 `json.loads/dumps` 序列化
- 所有 UUID 类型使用 `GUID()` + `uuid.UUID`
- Pydantic schemas 中 enum 字段使用对应的 Python enum 类型
- WebhookDeliveryLog.status_code 使用 `int | None`

**4. Architecture alignment:**
- 所有新增路由遵循 `app.include_router(xxx_router, prefix=API_PREFIX)` 模式
- 所有模型继承 `BaseModelMixin, Base`，使用 `Mapped[]` 类型注解
- 权限检查使用 `ensure_project_permission` + `PermissionResource.settings`
- 出站 HTTP 使用 httpx.AsyncClient，与现有 notification service 一致
- 测试使用 SQLite 内存数据库 + ASGITransport + dependency_overrides，与现有 conftest.py 模式一致

**5. Security:**
- Webhook 接收器使用 `webhook_token` 做身份验证（无需 auth header）
- 出站 Webhook 支持 HMAC-SHA256 签名（`X-RDTools-Signature` header）
- Integration config 中的 token 等敏感信息以 JSON 存储在数据库中，通过 HTTPS 传输
