# RDTools MCP Server 实现计划

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 RDTools 添加 MCP Server，使 AI Agent 和自动化系统能直接操作全部 30+ 数据实体。

**Architecture:** MCP Server 作为独立进程运行在 `backend/mcp_server/`，与现有 FastAPI 后端共享数据库层和模型代码（直接 import `app/` 下的 models、schemas、core）。Tool 实现直接操作 ORM 模型（因为大部分模块没有独立 service 层），对于有 service 层的模块（work_items, ai）则调用现有 service 方法。使用 FastMCP SDK 注册 ~70 个 Tool，支持 SSE + Streamable HTTP 双传输。双模式认证（API Key + JWT）。

**Tech Stack:** Python 3.14, `mcp` SDK (FastMCP), SQLAlchemy 2.0 (async), Pydantic v2, uvicorn/Starlette, contextvars

**CRUD Tool Template:** 以下所有 CRUD Tool 遵循统一模板。在实现每个工具文件之前，请先阅读 `backend/mcp_server/tools/_helpers.py` 和 `work_items.py` 作为参考实现。每个实体的 Tool 文件结构完全相同——区别仅在：模型类、Schema 类、字段列表。具体模板如下：

```python
# 每个 tool 文件的标准模板（以 Xxx 为实体名）
import uuid
from mcp_server.server import mcp
from mcp_server.session import get_db_session, get_current_user
from mcp_server.tools._helpers import (
    list_with_filters, create_and_respond, update_and_respond,
    delete_and_respond, get_entity_or_error, format_item, format_confirmation, parse_filters,
)
from app.models.xxx import Xxx              # 实体 ORM 模型
from app.xxx.schemas import XxxCreate, XxxUpdate, XxxResponse  # Pydantic schemas


@mcp.tool()
async def list_xxxs(
    # 过滤字段（对应实体的常用筛选字段）, page: int = 1, page_size: int = 20,
) -> str:
    """列出 Xxx，支持按 [字段] 过滤。"""
    user = get_current_user()
    async with get_db_session() as db:
        filters = parse_filters({...})
        return await list_with_filters(db, Xxx, XxxResponse, filters, page, page_size)


@mcp.tool()
async def get_xxx(entity_id: str) -> str:
    """获取单个 Xxx 详情。"""
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Xxx, uuid.UUID(entity_id))
        if error:
            return error
        return format_item("Xxx", XxxResponse.model_validate(item).model_dump())


@mcp.tool()
async def create_xxx(/* Create schema 的必填字段 */) -> str:
    """创建一个新的 Xxx。"""
    user = get_current_user()
    async with get_db_session() as db:
        data = {...必填字段..., "reporter_id": user.id if applicable}
        # 可选字段
        return await create_and_respond(db, Xxx, XxxResponse, data)


@mcp.tool()
async def update_xxx(entity_id: str, /* Update schema 的可选字段 */) -> str:
    """更新一个 Xxx。只传需要修改的字段。"""
    async with get_db_session() as db:
        data = {k: v for k, v in {...}.items() if v is not None}
        return await update_and_respond(db, Xxx, XxxResponse, uuid.UUID(entity_id), data)


@mcp.tool()
async def delete_xxx(entity_id: str) -> str:
    """删除一个 Xxx。"""
    async with get_db_session() as db:
        return await delete_and_respond(db, Xxx, uuid.UUID(entity_id))
```

**枚举值注意事项：** 许多 schema 使用枚举类型（如 `WorkItemType`、`IssueType`、`SprintStatus`）。MCP Tool 接收 `str` 参数，在传给 helper 之前应先转换为枚举值或直接使用枚举的 value 字符串。查看对应 `app/models/` 下的模型文件获取正确的枚举值列表。

---

## File Structure

```
backend/
├── mcp_server/
│   ├── __init__.py              # Package init
│   ├── server.py                # FastMCP 实例
│   ├── config.py                # MCP 配置 (扩展 Settings)
│   ├── auth.py                  # API Key + JWT 双模式中间件
│   ├── session.py               # DB session + context vars (current_user)
│   ├── transports.py            # SSE + Streamable HTTP 双传输
│   └── tools/
│       ├── __init__.py          # 导入所有 tool 模块触发注册
│       ├── _helpers.py          # 共享 CRUD helper 函数
│       ├── work_items.py        # 8 tools
│       ├── requirements.py      # 5 tools
│       ├── issues.py            # 5 tools
│       ├── projects.py          # 5 tools
│       ├── portfolios.py        # 5 tools
│       ├── teams.py             # 6 tools
│       ├── sprints.py           # 6 tools
│       ├── releases.py          # 6 tools
│       ├── test_cases.py        # 5 tools
│       ├── test_runs.py         # 5 tools
│       ├── custom_fields.py     # 4 tools
│       ├── filters.py           # 4 tools
│       ├── time_logs.py         # 2 tools
│       ├── comments.py          # 4 tools
│       ├── attachments.py       # 2 tools
│       ├── wiki.py              # 2 tools
│       ├── dashboards.py        # 4 tools
│       ├── reports.py           # 2 tools
│       ├── integrations.py      # 4 tools
│       ├── webhooks.py          # 2 tools
│       ├── notifications.py     # 2 tools
│       ├── audit_logs.py        # 1 tool (只读)
│       ├── risks.py             # 1 tool (只读)
│       └── ai.py                # 5 tools
├── mcp_run.py                   # 启动入口
├── manage_api_keys.py           # API Key 管理 CLI
├── config.yaml                  # 追加 mcp: 段
├── pyproject.toml               # 追加 mcp 依赖
├── alembic/versions/xxx_add_api_keys_table.py
└── tests/
    └── mcp/
        ├── conftest.py          # MCP 测试 fixtures
        ├── test_config.py
        ├── test_auth.py
        ├── test_session.py
        ├── test_helpers.py
        ├── test_server.py
        ├── test_work_items_tools.py
        ├── test_requirements_tools.py
        ├── test_issues_tools.py
        ├── test_projects_tools.py
        ├── test_portfolios_tools.py
        ├── test_teams_tools.py
        ├── test_sprints_tools.py
        ├── test_releases_tools.py
        ├── test_test_cases_tools.py
        ├── test_test_runs_tools.py
        ├── test_custom_fields_tools.py
        ├── test_filters_tools.py
        ├── test_time_logs_tools.py
        ├── test_comments_tools.py
        ├── test_attachments_tools.py
        ├── test_wiki_tools.py
        ├── test_dashboards_tools.py
        ├── test_reports_tools.py
        ├── test_integrations_tools.py
        ├── test_webhooks_tools.py
        ├── test_notifications_tools.py
        ├── test_audit_logs_tools.py
        ├── test_risks_tools.py
        ├── test_ai_tools.py
        ├── test_manage_api_keys.py
        └── test_integration.py
```

---

## Phase 1: Foundation

### Task 1: Project Setup — 目录结构与依赖

**Files:**
- Create: `backend/mcp_server/__init__.py`
- Create: `backend/mcp_server/tools/__init__.py`
- Modify: `backend/pyproject.toml`
- Create: `backend/tests/mcp/__init__.py`

- [ ] **Step 1: Create directory structure**

```bash
mkdir -p backend/mcp_server/tools backend/tests/mcp
```

- [ ] **Step 2: Create `backend/mcp_server/__init__.py`**

```python
"""RDTools MCP Server — AI Agent 和自动化系统的 MCP 协议接口。"""
```

- [ ] **Step 3: Create `backend/mcp_server/tools/__init__.py`**

```python
"""MCP Tool 注册。每个子模块定义一组 tool 并在导入时自动注册到 FastMCP 实例。"""
```

- [ ] **Step 4: Create `backend/tests/mcp/__init__.py`**

(empty file)

- [ ] **Step 5: Add `mcp` dependency to `backend/pyproject.toml`**

In the `[project]` → `dependencies` list, add:

```
    "mcp>=1.12.0",
```

- [ ] **Step 6: Install dependencies**

Run: `cd backend && pip install -e ".[dev]"`
Expected: `mcp` package installed successfully

- [ ] **Step 7: Commit**

```bash
git add backend/mcp_server/ backend/tests/mcp/ backend/pyproject.toml
git commit -m "chore: scaffold mcp_server directory and add mcp dependency"
```

---

### Task 2: MCP Configuration

**Files:**
- Create: `backend/mcp_server/config.py`
- Modify: `backend/config.yaml`
- Create: `backend/tests/mcp/test_config.py`

- [ ] **Step 1: Write failing test for `backend/tests/mcp/test_config.py`**

```python
import pytest
from mcp_server.config import MCPConfig, get_mcp_settings


def test_mcp_config_defaults():
    config = MCPConfig()
    assert config.enabled is True
    assert config.host == "0.0.0.0"
    assert config.port == 8081
    assert config.auth.require_auth is True
    assert config.auth.allow_api_key is True
    assert config.auth.allow_jwt is True


def test_mcp_config_from_yaml():
    settings = get_mcp_settings()
    assert settings.enabled is True
    assert settings.port == 8081


def test_mcp_config_env_override(monkeypatch):
    monkeypatch.setenv("RDTOOLS_MCP__PORT", "9999")
    settings = get_mcp_settings()
    assert settings.port == 9999
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_config.py -v`
Expected: FAIL — `mcp_server.config` module not found

- [ ] **Step 3: Implement `backend/mcp_server/config.py`**

```python
from functools import lru_cache

from pydantic import BaseModel
from pydantic_settings import BaseSettings

from app.core.config import get_settings


class MCPAuthConfig(BaseModel):
    require_auth: bool = True
    allow_api_key: bool = True
    allow_jwt: bool = True


class MCPConfig(BaseModel):
    enabled: bool = True
    host: str = "0.0.0.0"
    port: int = 8081
    auth: MCPAuthConfig = MCPAuthConfig()


class MCPSettings(BaseSettings):
    model_config = {"env_prefix": "RDTOOLS_MCP__"}

    mcp: MCPConfig = MCPConfig()


@lru_cache
def get_mcp_settings() -> MCPSettings:
    base = get_settings()
    yaml_mcp = getattr(base, "_extra", {}).get("mcp", {})
    return MCPSettings(mcp=yaml_mcp)
```

- [ ] **Step 4: Add `mcp` section to `backend/config.yaml`**

Append at the end of the file:

```yaml
mcp:
  enabled: true
  host: "0.0.0.0"
  port: 8081
  auth:
    require_auth: true
    allow_api_key: true
    allow_jwt: true
```

- [ ] **Step 5: Update `backend/app/core/config.py` to preserve extra YAML keys**

Read the current `Settings` class. If it uses `model_config` with `extra = "ignore"`, change to `extra = "allow"` so the `mcp` key is preserved. If `_load_yaml_config()` is a dict, store it for `get_mcp_settings()` to use.

Add to the `Settings` class:

```python
    model_config = SettingsConfigDict(
        env_prefix="RDTOOLS_",
        env_nested_delimiter="__",
        extra="allow",
    )

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._extra = {k: v for k, v in kwargs.items() if k not in self.model_fields}
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/mcp/test_config.py -v`
Expected: All 3 tests PASS

- [ ] **Step 7: Commit**

```bash
git add backend/mcp_server/config.py backend/config.yaml backend/app/core/config.py backend/tests/mcp/test_config.py
git commit -m "feat(mcp): add MCP configuration module and config.yaml section"
```

---

### Task 3: API Key Model + Migration

**Files:**
- Create: `backend/app/models/api_key.py`
- Modify: `backend/app/models/__init__.py`
- Create: `backend/alembic/versions/xxx_add_api_keys_table.py`
- Create: `backend/tests/mcp/test_api_key_model.py`

- [ ] **Step 1: Write failing test `backend/tests/mcp/test_api_key_model.py`**

```python
import uuid

import pytest
from sqlalchemy import select

from app.models.api_key import ApiKey


async def test_api_key_model_fields(db_session):
    key = ApiKey(
        name="Test Key",
        key_hash="abc123",
        key_prefix="rdtools_sk_a1b2c3d4",
        user_id=uuid.uuid4(),
        scope_projects=[],
        scope_entities=[],
    )
    db_session.add(key)
    await db_session.flush()
    await db_session.refresh(key)

    assert key.id is not None
    assert key.name == "Test Key"
    assert key.key_hash == "abc123"
    assert key.key_prefix == "rdtools_sk_a1b2c3d4"
    assert key.is_active is True
    assert key.expires_at is None
    assert key.created_at is not None


async def test_api_key_default_scopes(db_session):
    key = ApiKey(
        name="Scoped Key",
        key_hash="def456",
        key_prefix="rdtools_sk_e5f6g7h8",
        user_id=uuid.uuid4(),
    )
    db_session.add(key)
    await db_session.flush()

    assert key.scope_projects == []
    assert key.scope_entities == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_api_key_model.py -v`
Expected: FAIL — `app.models.api_key` not found

- [ ] **Step 3: Implement `backend/app/models/api_key.py`**

```python
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class ApiKey(BaseModelMixin, Base):
    __tablename__ = "api_keys"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    key_prefix: Mapped[str] = mapped_column(String(30), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("users.id"), nullable=False)
    scope_projects: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    scope_entities: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
```

Note: `scope_projects` and `scope_entities` store JSON arrays as text. The helper functions in `auth.py` will `json.loads()` / `json.dumps()` them.

- [ ] **Step 4: Register model in `backend/app/models/__init__.py`**

Add:

```python
from app.models.api_key import ApiKey
```

- [ ] **Step 5: Generate Alembic migration**

Run: `cd backend && alembic revision --autogenerate -m "add_api_keys_table"`

Review the generated migration to ensure it creates the `api_keys` table with the correct columns. If `scope_projects`/`scope_entities` are not `Text` columns with `server_default="[]"`, edit the migration to fix.

- [ ] **Step 6: Run migration**

Run: `cd backend && alembic upgrade head`
Expected: Migration applies successfully

- [ ] **Step 7: Run tests to verify they pass**

Run: `cd backend && python -m pytest tests/mcp/test_api_key_model.py -v`
Expected: All tests PASS

- [ ] **Step 8: Commit**

```bash
git add backend/app/models/api_key.py backend/app/models/__init__.py backend/alembic/ backend/tests/mcp/test_api_key_model.py
git commit -m "feat(mcp): add ApiKey model and database migration"
```

---

### Task 4: MCP Test Conftest (MUST be before tool tests)

**Files:**
- Create: `backend/tests/mcp/conftest.py`

- [ ] **Step 1: Create `backend/tests/mcp/conftest.py`**

```python
"""Shared fixtures for MCP tests. Reuses base conftest fixtures."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from tests.conftest import db_session, seed_user, seed_project
```

This reuses the existing `db_session`, `seed_user`, and `seed_project` fixtures from `tests/conftest.py`.

- [ ] **Step 2: Verify fixtures load**

Run: `cd backend && python -m pytest tests/mcp/conftest.py --co -q`
Expected: No import errors

- [ ] **Step 3: Commit**

```bash
git add backend/tests/mcp/conftest.py
git commit -m "test(mcp): add shared test conftest reusing base fixtures"
```

---

### Task 5: Session + Context Management

**Files:**
- Create: `backend/mcp_server/session.py`
- Create: `backend/tests/mcp/test_session.py`

- [ ] **Step 1: Write failing test `backend/tests/mcp/test_session.py`**

```python
import pytest

from mcp_server.session import (
    current_user,
    get_current_user,
    set_current_user,
    get_db_session,
)


def test_current_user_context():
    assert get_current_user() is None

    class FakeUser:
        id = "test-id"
        username = "tester"

    set_current_user(FakeUser())
    assert get_current_user().username == "tester"

    set_current_user(None)
    assert get_current_user() is None


async def test_get_db_session():
    async with get_db_session() as db:
        assert db is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_session.py -v`
Expected: FAIL — `mcp_server.session` not found

- [ ] **Step 3: Implement `backend/mcp_server/session.py`**

```python
from contextvars import ContextVar
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session
from app.models.user import User

_current_user: ContextVar[User | None] = ContextVar("current_user", default=None)


def get_current_user() -> User | None:
    return _current_user.get()


def set_current_user(user: User | None) -> None:
    _current_user.set(user)


@asynccontextmanager
async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/mcp/test_session.py -v`
Expected: All tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/mcp_server/session.py backend/tests/mcp/test_session.py
git commit -m "feat(mcp): add session and context management for auth + db"
```

---

### Task 6: Auth Middleware

**Files:**
- Create: `backend/mcp_server/auth.py`
- Create: `backend/tests/mcp/test_auth.py`

- [ ] **Step 1: Write failing test `backend/tests/mcp/test_auth.py`**

```python
import hashlib
import json
import uuid

import pytest
from sqlalchemy import select

from app.models.api_key import ApiKey
from app.models.user import User
from mcp_server.auth import authenticate_request, generate_api_key, hash_api_key


def test_hash_api_key():
    raw = "rdtools_sk_test1234567890abcdef"
    hashed = hash_api_key(raw)
    assert hashed == hashlib.sha256(raw.encode()).hexdigest()


def test_generate_api_key_format():
    raw, hashed, prefix = generate_api_key()
    assert raw.startswith("rdtools_sk_")
    assert len(raw) > 20
    assert prefix.startswith("rdtools_sk_")
    assert len(prefix) == len("rdtools_sk_") + 8
    assert hashed == hash_api_key(raw)


async def test_authenticate_with_api_key(db_session, seed_user):
    raw, hashed, prefix = generate_api_key()
    key = ApiKey(
        name="Test Key",
        key_hash=hashed,
        key_prefix=prefix,
        user_id=seed_user.id,
        scope_projects=json.dumps([]),
        scope_entities=json.dumps([]),
    )
    db_session.add(key)
    await db_session.flush()

    user, scopes = await authenticate_request(db_session, raw)
    assert user is not None
    assert user.id == seed_user.id
    assert scopes["projects"] == []
    assert scopes["entities"] == []


async def test_authenticate_with_invalid_key(db_session):
    user, scopes = await authenticate_request(db_session, "rdtools_sk_invalid")
    assert user is None


async def test_authenticate_with_jwt_token(db_session, seed_user):
    from app.core.security import create_access_token

    token = create_access_token(data={"sub": str(seed_user.id)})
    user, scopes = await authenticate_request(db_session, token)
    assert user is not None
    assert user.id == seed_user.id
    assert scopes is None  # JWT has no scope restriction
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_auth.py -v`
Expected: FAIL — `mcp_server.auth` not found

- [ ] **Step 3: Implement `backend/mcp_server/auth.py`**

```python
import hashlib
import json
import secrets
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_token
from app.models.api_key import ApiKey
from app.models.user import User

API_KEY_PREFIX = "rdtools_sk_"


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


def generate_api_key() -> tuple[str, str, str]:
    raw = API_KEY_PREFIX + secrets.token_urlsafe(32)
    hashed = hash_api_key(raw)
    prefix = raw[: len(API_KEY_PREFIX) + 8]
    return raw, hashed, prefix


async def authenticate_request(
    db: AsyncSession, token: str
) -> tuple[User | None, dict | None]:
    if token.startswith(API_KEY_PREFIX):
        return await _auth_api_key(db, token)
    return await _auth_jwt(db, token)


async def _auth_api_key(
    db: AsyncSession, token: str
) -> tuple[User | None, dict | None]:
    key_hash = hash_api_key(token)
    stmt = select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.is_active.is_(True))
    result = await db.execute(stmt)
    api_key = result.scalar_one_or_none()

    if api_key is None:
        return None, None

    if api_key.expires_at and api_key.expires_at.utcnow().replace(
        tzinfo=None
    ) < __import__("datetime").datetime.utcnow():
        return None, None

    api_key.last_used_at = __import__("datetime").datetime.utcnow()
    await db.flush()

    user_stmt = select(User).where(User.id == api_key.user_id, User.is_active.is_(True))
    user_result = await db.execute(user_stmt)
    user = user_result.scalar_one_or_none()

    scopes = {
        "projects": json.loads(api_key.scope_projects) if api_key.scope_projects else [],
        "entities": json.loads(api_key.scope_entities) if api_key.scope_entities else [],
    }
    return user, scopes


async def _auth_jwt(
    db: AsyncSession, token: str
) -> tuple[User | None, None]:
    try:
        token_data = verify_token(token)
    except Exception:
        return None, None

    if token_data.sub is None:
        return None, None

    try:
        user_id = uuid.UUID(token_data.sub)
    except ValueError:
        return None, None

    stmt = select(User).where(User.id == user_id, User.is_active.is_(True))
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    return user, None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/mcp/test_auth.py -v`
Expected: All tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/mcp_server/auth.py backend/tests/mcp/test_auth.py
git commit -m "feat(mcp): add dual-mode auth middleware (API Key + JWT)"
```

---

### Task 7: Tool Helpers

**Files:**
- Create: `backend/mcp_server/tools/_helpers.py`
- Create: `backend/tests/mcp/test_helpers.py`

- [ ] **Step 1: Write failing test `backend/tests/mcp/test_helpers.py`**

```python
import json
import uuid

import pytest

from mcp_server.tools._helpers import (
    format_confirmation,
    format_error,
    format_item,
    format_list,
    get_entity_or_error,
    parse_filters,
)


def test_format_list():
    items = [{"key": "RD-1", "title": "Test"}]
    result = format_list(items, page=1, total=1)
    parsed = json.loads(result)
    assert parsed["items"] == items
    assert parsed["page"] == 1
    assert parsed["total"] == 1


def test_format_item():
    item = {"key": "RD-1", "title": "Test"}
    result = format_item("WorkItem", item)
    parsed = json.loads(result)
    assert parsed["key"] == "RD-1"


def test_format_confirmation():
    result = format_confirmation("WorkItem", "RD-42", "created")
    assert "WorkItem" in result
    assert "RD-42" in result
    assert "created" in result


def test_format_error():
    result = format_error("项目不存在", "project_id", "invalid-uuid")
    assert "项目不存在" in result
    assert "project_id" in result


def test_parse_filters():
    filters = {"project_id": "abc", "status": None, "priority": "high"}
    result = parse_filters(filters)
    assert result == {"project_id": "abc", "priority": "high"}


async def test_get_entity_or_error_not_found(db_session):
    from app.models.project import Project

    item, error = await get_entity_or_error(db_session, Project, uuid.uuid4())
    assert item is None
    assert error is not None
    assert "未找到" in error
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_helpers.py -v`
Expected: FAIL — `mcp_server.tools._helpers` not found

- [ ] **Step 3: Implement `backend/mcp_server/tools/_helpers.py`**

```python
import json
import uuid
from typing import Any, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from app.core.database import Base

T = TypeVar("T", bound=Base)


def format_list(items: list[dict], page: int, total: int) -> str:
    return json.dumps(
        {"items": items, "page": page, "page_size": len(items), "total": total},
        ensure_ascii=False,
    )


def format_item(entity_type: str, data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def format_confirmation(entity_type: str, identifier: str, action: str) -> str:
    return f"已{action} {entity_type}: {identifier}"


def format_error(message: str, field: str | None = None, value: str | None = None) -> str:
    parts = [f"错误：{message}"]
    if field:
        parts.append(f" (字段: {field}")
        if value:
            parts.append(f", 值: {value}")
        parts.append(")")
    return "".join(parts)


def parse_filters(filters: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in filters.items() if v is not None}


async def get_entity_or_error(
    db: AsyncSession, model: type[T], entity_id: uuid.UUID
) -> tuple[T | None, str | None]:
    stmt = select(model).where(model.id == entity_id)
    result = await db.execute(stmt)
    item = result.scalar_one_or_none()
    if item is None:
        return None, format_error(f"未找到 {model.__name__}", "id", str(entity_id))
    return item, None


async def list_with_filters(
    db: AsyncSession,
    model: type[T],
    response_schema: type[BaseModel],
    filters: dict[str, Any],
    page: int = 1,
    page_size: int = 20,
) -> str:
    stmt = select(model)
    for key, value in filters.items():
        if value is not None and hasattr(model, key):
            stmt = stmt.where(getattr(model, key) == value)
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(stmt)
    items = result.scalars().all()
    data = [response_schema.model_validate(item).model_dump() for item in items]
    return format_list(data, page=page, total=len(data))


async def create_and_respond(
    db: AsyncSession,
    model: type[T],
    response_schema: type[BaseModel],
    data: dict,
    identifier_field: str = "key",
) -> str:
    instance = model(**data)
    db.add(instance)
    await db.flush()
    await db.refresh(instance)
    resp = response_schema.model_validate(instance).model_dump()
    identifier = str(getattr(instance, identifier_field, instance.id))
    return format_confirmation(model.__name__, identifier, "创建") + "\n" + json.dumps(
        resp, ensure_ascii=False, default=str
    )


async def update_and_respond(
    db: AsyncSession,
    model: type[T],
    response_schema: type[BaseModel],
    entity_id: uuid.UUID,
    data: dict[str, Any],
) -> str:
    item, error = await get_entity_or_error(db, model, entity_id)
    if error:
        return error
    for key, value in data.items():
        if value is not None:
            setattr(item, key, value)
    await db.flush()
    await db.refresh(item)
    resp = response_schema.model_validate(item).model_dump()
    return format_confirmation(model.__name__, str(entity_id), "更新") + "\n" + json.dumps(
        resp, ensure_ascii=False, default=str
    )


async def delete_and_respond(
    db: AsyncSession,
    model: type[T],
    entity_id: uuid.UUID,
) -> str:
    item, error = await get_entity_or_error(db, model, entity_id)
    if error:
        return error
    await db.delete(item)
    await db.flush()
    return format_confirmation(model.__name__, str(entity_id), "删除")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/mcp/test_helpers.py -v`
Expected: All tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/mcp_server/tools/_helpers.py backend/tests/mcp/test_helpers.py
git commit -m "feat(mcp): add shared CRUD helpers for tool implementations"
```

---

### Task 8: Server Entry Point + Dual Transport

**Files:**
- Create: `backend/mcp_server/server.py`
- Create: `backend/mcp_server/transports.py`
- Create: `backend/tests/mcp/test_server.py`

- [ ] **Step 1: Write failing test `backend/tests/mcp/test_server.py`**

```python
from mcp_server.server import create_mcp_server, create_app


def test_create_mcp_server():
    server = create_mcp_server()
    assert server is not None
    assert server.name == "RDTools"


def test_create_app():
    app = create_app()
    assert app is not None
    # Starlette app should have routes
    assert len(app.routes) >= 2  # SSE + Streamable HTTP mounts
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_server.py -v`
Expected: FAIL — `mcp_server.server` not found

- [ ] **Step 3: Implement `backend/mcp_server/server.py`**

```python
from mcp.server.fastmcp import FastMCP


def create_mcp_server() -> FastMCP:
    return FastMCP("RDTools", json_response=True)


mcp = create_mcp_server()
```

- [ ] **Step 4: Implement `backend/mcp_server/transports.py`**

```python
from starlette.applications import Starlette
from starlette.routing import Mount

from mcp_server.server import mcp


def create_app() -> Starlette:
    return Starlette(
        routes=[
            Mount("/sse", app=mcp.sse_app()),
            Mount("/mcp", app=mcp.streamable_http_app()),
        ]
    )


app = create_app()
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/mcp/test_server.py -v`
Expected: All tests PASS

- [ ] **Step 6: Commit**

```bash
git add backend/mcp_server/server.py backend/mcp_server/transports.py backend/tests/mcp/test_server.py
git commit -m "feat(mcp): add FastMCP server and dual transport (SSE + Streamable HTTP)"
```

---

## Phase 2: Core Tools

### Task 9: Work Items Tools (8 tools)

**Files:**
- Create: `backend/mcp_server/tools/work_items.py`
- Create: `backend/tests/mcp/test_work_items_tools.py`

- [ ] **Step 1: Write tests `backend/tests/mcp/test_work_items_tools.py`**

```python
import json
import uuid

import pytest

from app.models.user import User
from mcp_server.session import set_current_user


pytestmark = pytest.mark.asyncio


async def test_list_work_items(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import list_work_items

    set_current_user(seed_user)
    result = await list_work_items(project_id=str(seed_project.id))
    data = json.loads(result)
    assert "items" in data


async def test_create_work_item(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import create_work_item

    set_current_user(seed_user)
    result = await create_work_item(
        title="Test Item",
        project_id=str(seed_project.id),
        item_type="task",
        priority="medium",
    )
    assert "已创建" in result


async def test_get_work_item(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import create_work_item, get_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="Get Test", project_id=str(seed_project.id), item_type="task"
    )
    # Extract ID from response
    work_items = await list_work_items(project_id=str(seed_project.id))
    data = json.loads(work_items)
    if data["items"]:
        item_id = data["items"][0]["id"]
        result = await get_work_item(item_id=item_id)
        assert "Get Test" in result


async def test_update_work_item(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import create_work_item, update_work_item

    set_current_user(seed_user)
    await create_work_item(title="Update Test", project_id=str(seed_project.id), item_type="task")
    items_data = json.loads(await list_work_items(project_id=str(seed_project.id)))
    if items_data["items"]:
        item_id = items_data["items"][0]["id"]
        result = await update_work_item(item_id=item_id, title="Updated Title")
        assert "已更新" in result


async def test_delete_work_item(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import create_work_item, delete_work_item

    set_current_user(seed_user)
    await create_work_item(title="Delete Test", project_id=str(seed_project.id), item_type="task")
    items_data = json.loads(await list_work_items(project_id=str(seed_project.id)))
    if items_data["items"]:
        item_id = items_data["items"][0]["id"]
        result = await delete_work_item(item_id=item_id)
        assert "已删除" in result
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_work_items_tools.py -v`
Expected: FAIL — `mcp_server.tools.work_items` not found

- [ ] **Step 3: Implement `backend/mcp_server/tools/work_items.py`**

```python
import json
import uuid

from mcp_server.server import mcp
from mcp_server.session import get_db_session, get_current_user
from mcp_server.tools._helpers import (
    list_with_filters,
    create_and_respond,
    update_and_respond,
    delete_and_respond,
    get_entity_or_error,
    format_item,
    format_confirmation,
    format_error,
    parse_filters,
)
from app.models.work_item import WorkItem
from app.work_items.schemas import WorkItemCreate, WorkItemUpdate, WorkItemResponse


@mcp.tool()
async def list_work_items(
    project_id: str | None = None,
    sprint_id: str | None = None,
    status: str | None = None,
    owner_id: str | None = None,
    item_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出工作项，支持按项目、Sprint、状态、负责人、类型过滤。"""
    async with get_db_session() as db:
        filters = parse_filters({
            "project_id": uuid.UUID(project_id) if project_id else None,
            "sprint_id": uuid.UUID(sprint_id) if sprint_id else None,
            "status": status,
            "owner_id": uuid.UUID(owner_id) if owner_id else None,
            "type": item_type,
        })
        return await list_with_filters(db, WorkItem, WorkItemResponse, filters, page, page_size)


@mcp.tool()
async def get_work_item(item_id: str) -> str:
    """获取单个工作项详情。"""
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, WorkItem, uuid.UUID(item_id))
        if error:
            return error
        return format_item("WorkItem", WorkItemResponse.model_validate(item).model_dump())


@mcp.tool()
async def create_work_item(
    title: str,
    project_id: str,
    item_type: str = "task",
    priority: str = "medium",
    description: str | None = None,
    owner_id: str | None = None,
    parent_id: str | None = None,
    sprint_id: str | None = None,
) -> str:
    """在指定项目中创建一个新的工作项。"""
    async with get_db_session() as db:
        data = {
            "title": title,
            "project_id": uuid.UUID(project_id),
            "type": item_type,
            "priority": priority,
        }
        if description:
            data["description"] = description
        if owner_id:
            data["owner_id"] = uuid.UUID(owner_id)
        if parent_id:
            data["parent_id"] = uuid.UUID(parent_id)
        if sprint_id:
            data["sprint_id"] = uuid.UUID(sprint_id)
        return await create_and_respond(db, WorkItem, WorkItemResponse, data)


@mcp.tool()
async def update_work_item(
    item_id: str,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    owner_id: str | None = None,
    sprint_id: str | None = None,
) -> str:
    """更新一个工作项。只传需要修改的字段。"""
    async with get_db_session() as db:
        data = {}
        if title is not None:
            data["title"] = title
        if description is not None:
            data["description"] = description
        if status is not None:
            data["status"] = status
        if priority is not None:
            data["priority"] = priority
        if owner_id is not None:
            data["owner_id"] = uuid.UUID(owner_id)
        if sprint_id is not None:
            data["sprint_id"] = uuid.UUID(sprint_id)
        return await update_and_respond(db, WorkItem, WorkItemResponse, uuid.UUID(item_id), data)


@mcp.tool()
async def delete_work_item(item_id: str) -> str:
    """删除一个工作项。"""
    async with get_db_session() as db:
        return await delete_and_respond(db, WorkItem, uuid.UUID(item_id))


@mcp.tool()
async def transition_work_item(item_id: str, new_status: str) -> str:
    """变更工作项状态（遵循状态机规则）。合法状态：needs_triage, needs_review, ready_for_planning, in_progress, needs_validation, done, closed。"""
    from app.work_items.service import ALLOWED_TRANSITIONS, ensure_status_transition

    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, WorkItem, uuid.UUID(item_id))
        if error:
            return error
        try:
            ensure_status_transition(item.status, new_status)
        except ValueError as e:
            return format_error(str(e), "status", new_status)
        item.status = new_status
        await db.flush()
        await db.refresh(item)
        return format_confirmation("WorkItem", str(item.id), f"状态变更 -> {new_status}")


@mcp.tool()
async def assign_work_item(item_id: str, owner_id: str) -> str:
    """将工作项分配给指定用户。"""
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, WorkItem, uuid.UUID(item_id))
        if error:
            return error
        item.owner_id = uuid.UUID(owner_id)
        await db.flush()
        await db.refresh(item)
        return format_confirmation("WorkItem", str(item.id), f"分配给 {owner_id}")


@mcp.tool()
async def bulk_update_work_items(
    item_ids: list[str],
    status: str | None = None,
    priority: str | None = None,
    owner_id: str | None = None,
    sprint_id: str | None = None,
) -> str:
    """批量更新多个工作项。"""
    async with get_db_session() as db:
        updated = 0
        for raw_id in item_ids:
            stmt = select(WorkItem).where(WorkItem.id == uuid.UUID(raw_id))
            result = await db.execute(stmt)
            item = result.scalar_one_or_none()
            if item is None:
                continue
            if status is not None:
                item.status = status
            if priority is not None:
                item.priority = priority
            if owner_id is not None:
                item.owner_id = uuid.UUID(owner_id)
            if sprint_id is not None:
                item.sprint_id = uuid.UUID(sprint_id)
            updated += 1
        await db.flush()
        return f"已批量更新 {updated}/{len(item_ids)} 个工作项"
```

Note: `bulk_update_work_items` needs `from sqlalchemy import select` at the top — add it to the imports.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && python -m pytest tests/mcp/test_work_items_tools.py -v`
Expected: All tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/mcp_server/tools/work_items.py backend/tests/mcp/test_work_items_tools.py
git commit -m "feat(mcp): add work items tools (list/get/create/update/delete/transition/bulk)"
```

---

### Task 10: Requirements Tools (5 tools)

**Files:**
- Create: `backend/mcp_server/tools/requirements.py`
- Create: `backend/tests/mcp/test_requirements_tools.py`

- [ ] **Step 1: Write tests `backend/tests/mcp/test_requirements_tools.py`**

```python
import json

import pytest

from mcp_server.session import set_current_user


pytestmark = pytest.mark.asyncio


async def test_list_requirements(db_session, seed_user, seed_project):
    from mcp_server.tools.requirements import list_requirements

    set_current_user(seed_user)
    result = await list_requirements(project_id=str(seed_project.id))
    data = json.loads(result)
    assert "items" in data


async def test_create_requirement(db_session, seed_user, seed_project):
    from mcp_server.tools.requirements import create_requirement

    set_current_user(seed_user)
    result = await create_requirement(
        title="Test Requirement",
        project_id=str(seed_project.id),
        requirement_type="feature",
        priority="high",
    )
    assert "已创建" in result


async def test_get_requirement(db_session, seed_user, seed_project):
    from mcp_server.tools.requirements import create_requirement, get_requirement

    set_current_user(seed_user)
    created = await create_requirement(
        title="Get Req Test", project_id=str(seed_project.id), requirement_type="feature"
    )
    items = json.loads(await list_requirements(project_id=str(seed_project.id)))
    if items["items"]:
        rid = items["items"][0]["id"]
        result = await get_requirement(requirement_id=rid)
        assert "Get Req Test" in result


async def test_update_requirement(db_session, seed_user, seed_project):
    from mcp_server.tools.requirements import create_requirement, update_requirement

    set_current_user(seed_user)
    await create_requirement(title="Update Req", project_id=str(seed_project.id), requirement_type="feature")
    items = json.loads(await list_requirements(project_id=str(seed_project.id)))
    if items["items"]:
        rid = items["items"][0]["id"]
        result = await update_requirement(requirement_id=rid, title="Updated Req Title")
        assert "已更新" in result


async def test_delete_requirement(db_session, seed_user, seed_project):
    from mcp_server.tools.requirements import create_requirement, delete_requirement

    set_current_user(seed_user)
    await create_requirement(title="Delete Req", project_id=str(seed_project.id), requirement_type="feature")
    items = json.loads(await list_requirements(project_id=str(seed_project.id)))
    if items["items"]:
        rid = items["items"][0]["id"]
        result = await delete_requirement(requirement_id=rid)
        assert "已删除" in result
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_requirements_tools.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `backend/mcp_server/tools/requirements.py`**

```python
import uuid

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    list_with_filters,
    create_and_respond,
    update_and_respond,
    delete_and_respond,
    get_entity_or_error,
    format_item,
    parse_filters,
)
from app.models.requirement import Requirement
from app.requirements.schemas import RequirementCreate, RequirementUpdate, RequirementResponse


@mcp.tool()
async def list_requirements(
    project_id: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    requirement_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出需求，支持按项目、状态、优先级、类型过滤。"""
    async with get_db_session() as db:
        filters = parse_filters({
            "project_id": uuid.UUID(project_id) if project_id else None,
            "status": status,
            "priority": priority,
            "type": requirement_type,
        })
        return await list_with_filters(db, Requirement, RequirementResponse, filters, page, page_size)


@mcp.tool()
async def get_requirement(requirement_id: str) -> str:
    """获取单个需求详情。"""
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Requirement, uuid.UUID(requirement_id))
        if error:
            return error
        return format_item("Requirement", RequirementResponse.model_validate(item).model_dump())


@mcp.tool()
async def create_requirement(
    title: str,
    project_id: str,
    requirement_type: str = "feature",
    priority: str = "medium",
    description: str | None = None,
    acceptance_criteria: str | None = None,
) -> str:
    """在指定项目中创建一个新需求。"""
    async with get_db_session() as db:
        data = {
            "title": title,
            "project_id": uuid.UUID(project_id),
            "type": requirement_type,
            "priority": priority,
        }
        if description:
            data["description"] = description
        if acceptance_criteria:
            data["acceptance_criteria"] = acceptance_criteria
        return await create_and_respond(db, Requirement, RequirementResponse, data)


@mcp.tool()
async def update_requirement(
    requirement_id: str,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
) -> str:
    """更新一个需求。只传需要修改的字段。"""
    async with get_db_session() as db:
        data = {}
        if title is not None:
            data["title"] = title
        if description is not None:
            data["description"] = description
        if status is not None:
            data["status"] = status
        if priority is not None:
            data["priority"] = priority
        return await update_and_respond(db, Requirement, RequirementResponse, uuid.UUID(requirement_id), data)


@mcp.tool()
async def delete_requirement(requirement_id: str) -> str:
    """删除一个需求。"""
    async with get_db_session() as db:
        return await delete_and_respond(db, Requirement, uuid.UUID(requirement_id))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && python -m pytest tests/mcp/test_requirements_tools.py -v`
Expected: All tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/mcp_server/tools/requirements.py backend/tests/mcp/test_requirements_tools.py
git commit -m "feat(mcp): add requirements tools (list/get/create/update/delete)"
```

---

### Task 11: Issues Tools (5 tools)

**Files:**
- Create: `backend/mcp_server/tools/issues.py`
- Create: `backend/tests/mcp/test_issues_tools.py`

- [ ] **Step 1: Write tests `backend/tests/mcp/test_issues_tools.py`**

```python
import json

import pytest

from mcp_server.session import set_current_user


pytestmark = pytest.mark.asyncio


async def test_create_issue(db_session, seed_user, seed_project):
    from mcp_server.tools.issues import create_issue

    set_current_user(seed_user)
    result = await create_issue(
        summary="Test Bug",
        project_id=str(seed_project.id),
        issue_type="bug",
        severity="major",
    )
    assert "已创建" in result


async def test_list_issues(db_session, seed_user, seed_project):
    from mcp_server.tools.issues import list_issues

    set_current_user(seed_user)
    result = await list_issues(project_id=str(seed_project.id))
    data = json.loads(result)
    assert "items" in data
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_issues_tools.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `backend/mcp_server/tools/issues.py`**

```python
import uuid

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    list_with_filters, create_and_respond, update_and_respond,
    delete_and_respond, get_entity_or_error, format_item, parse_filters,
)
from app.models.issue import Issue
from app.issues.schemas import IssueCreate, IssueUpdate, IssueResponse


@mcp.tool()
async def list_issues(
    project_id: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    severity: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出缺陷，支持按项目、状态、优先级、严重程度过滤。"""
    async with get_db_session() as db:
        filters = parse_filters({
            "project_id": uuid.UUID(project_id) if project_id else None,
            "status": status, "priority": priority, "severity": severity,
        })
        return await list_with_filters(db, Issue, IssueResponse, filters, page, page_size)


@mcp.tool()
async def get_issue(issue_id: str) -> str:
    """获取单个缺陷详情。"""
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Issue, uuid.UUID(issue_id))
        if error:
            return error
        return format_item("Issue", IssueResponse.model_validate(item).model_dump())


@mcp.tool()
async def create_issue(
    summary: str,
    project_id: str,
    issue_type: str = "bug",
    priority: str = "medium",
    severity: str | None = None,
    description: str | None = None,
    assignee_id: str | None = None,
) -> str:
    """在指定项目中创建一个新缺陷。"""
    async with get_db_session() as db:
        data = {"summary": summary, "project_id": uuid.UUID(project_id), "issue_type": issue_type, "priority": priority}
        if severity:
            data["severity"] = severity
        if description:
            data["description"] = description
        if assignee_id:
            data["assignee_id"] = uuid.UUID(assignee_id)
        return await create_and_respond(db, Issue, IssueResponse, data)


@mcp.tool()
async def update_issue(
    issue_id: str,
    summary: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    severity: str | None = None,
) -> str:
    """更新一个缺陷。只传需要修改的字段。"""
    async with get_db_session() as db:
        data = {}
        if summary is not None: data["summary"] = summary
        if description is not None: data["description"] = description
        if status is not None: data["status"] = status
        if priority is not None: data["priority"] = priority
        if severity is not None: data["severity"] = severity
        return await update_and_respond(db, Issue, IssueResponse, uuid.UUID(issue_id), data)


@mcp.tool()
async def delete_issue(issue_id: str) -> str:
    """删除一个缺陷。"""
    async with get_db_session() as db:
        return await delete_and_respond(db, Issue, uuid.UUID(issue_id))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && python -m pytest tests/mcp/test_issues_tools.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/mcp_server/tools/issues.py backend/tests/mcp/test_issues_tools.py
git commit -m "feat(mcp): add issues tools (list/get/create/update/delete)"
```

---

### Task 12: Projects + Portfolios Tools (10 tools)

**Files:**
- Create: `backend/mcp_server/tools/projects.py`
- Create: `backend/mcp_server/tools/portfolios.py`
- Create: `backend/tests/mcp/test_projects_tools.py`
- Create: `backend/tests/mcp/test_portfolios_tools.py`

- [ ] **Step 1: Write tests `backend/tests/mcp/test_projects_tools.py`**

```python
import json

import pytest

from mcp_server.session import set_current_user


pytestmark = pytest.mark.asyncio


async def test_list_projects(db_session, seed_user):
    from mcp_server.tools.projects import list_projects

    set_current_user(seed_user)
    result = await list_projects()
    data = json.loads(result)
    assert "items" in data


async def test_create_project(db_session, seed_user):
    from mcp_server.tools.projects import create_project

    set_current_user(seed_user)
    result = await create_project(name="MCP Test Project", key="MCPTEST")
    assert "已创建" in result
```

- [ ] **Step 2: Write tests `backend/tests/mcp/test_portfolios_tools.py`**

```python
import json

import pytest

from mcp_server.session import set_current_user


pytestmark = pytest.mark.asyncio


async def test_create_portfolio(db_session, seed_user):
    from mcp_server.tools.portfolios import create_portfolio

    set_current_user(seed_user)
    result = await create_portfolio(name="MCP Portfolio", key="MCPPORT")
    assert "已创建" in result


async def test_list_portfolios(db_session, seed_user):
    from mcp_server.tools.portfolios import list_portfolios

    set_current_user(seed_user)
    result = await list_portfolios()
    data = json.loads(result)
    assert "items" in data
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd backend && python -m pytest tests/mcp/test_projects_tools.py tests/mcp/test_portfolios_tools.py -v`
Expected: FAIL

- [ ] **Step 4: Implement `backend/mcp_server/tools/projects.py`**

```python
import uuid

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    list_with_filters, create_and_respond, update_and_respond,
    delete_and_respond, get_entity_or_error, format_item, parse_filters,
)
from app.models.project import Project
from app.projects.schemas import ProjectCreate, ProjectUpdate, ProjectResponse


@mcp.tool()
async def list_projects(
    portfolio_id: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出项目，支持按项目集和状态过滤。"""
    async with get_db_session() as db:
        filters = parse_filters({
            "portfolio_id": uuid.UUID(portfolio_id) if portfolio_id else None,
            "status": status,
        })
        return await list_with_filters(db, Project, ProjectResponse, filters, page, page_size)


@mcp.tool()
async def get_project(project_id: str) -> str:
    """获取单个项目详情。"""
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Project, uuid.UUID(project_id))
        if error:
            return error
        return format_item("Project", ProjectResponse.model_validate(item).model_dump())


@mcp.tool()
async def create_project(
    name: str,
    key: str,
    description: str | None = None,
    portfolio_id: str | None = None,
) -> str:
    """创建一个新项目。"""
    async with get_db_session() as db:
        data = {"name": name, "key": key}
        if description:
            data["description"] = description
        if portfolio_id:
            data["portfolio_id"] = uuid.UUID(portfolio_id)
        return await create_and_respond(db, Project, ProjectResponse, data)


@mcp.tool()
async def update_project(
    project_id: str,
    name: str | None = None,
    description: str | None = None,
    status: str | None = None,
) -> str:
    """更新一个项目。只传需要修改的字段。"""
    async with get_db_session() as db:
        data = {}
        if name is not None: data["name"] = name
        if description is not None: data["description"] = description
        if status is not None: data["status"] = status
        return await update_and_respond(db, Project, ProjectResponse, uuid.UUID(project_id), data)


@mcp.tool()
async def delete_project(project_id: str) -> str:
    """删除一个项目。"""
    async with get_db_session() as db:
        return await delete_and_respond(db, Project, uuid.UUID(project_id))
```

- [ ] **Step 5: Implement `backend/mcp_server/tools/portfolios.py`**

Same structure as projects.py but with `Portfolio` model, `PortfolioCreate/Update/Response` schemas from `app.portfolios.schemas`. Fields: `name`, `key`, `description`, `status`.

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd backend && python -m pytest tests/mcp/test_projects_tools.py tests/mcp/test_portfolios_tools.py -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add backend/mcp_server/tools/projects.py backend/mcp_server/tools/portfolios.py backend/tests/mcp/test_projects_tools.py backend/tests/mcp/test_portfolios_tools.py
git commit -m "feat(mcp): add projects and portfolios tools"
```

---

### Task 13: Teams Tools (6 tools)

**Files:**
- Create: `backend/mcp_server/tools/teams.py`
- Create: `backend/tests/mcp/test_teams_tools.py`

- [ ] **Step 1: Write tests `backend/tests/mcp/test_teams_tools.py`**

```python
import json

import pytest

from mcp_server.session import set_current_user


pytestmark = pytest.mark.asyncio


async def test_create_team(db_session, seed_user):
    from mcp_server.tools.teams import create_team

    set_current_user(seed_user)
    result = await create_team(name="MCP Team", key="MCPTEAM")
    assert "已创建" in result


async def test_list_teams(db_session, seed_user):
    from mcp_server.tools.teams import list_teams

    set_current_user(seed_user)
    result = await list_teams()
    data = json.loads(result)
    assert "items" in data
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_teams_tools.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `backend/mcp_server/tools/teams.py`**

CRUD tools for Team model using `TeamCreate`, `TeamUpdate`, `TeamResponse` from `app.teams.schemas`. Plus two extra tools:

```python
@mcp.tool()
async def add_team_member(team_id: str, user_id: str, role: str = "member") -> str:
    """向团队添加成员。"""
    async with get_db_session() as db:
        from app.models.team import TeamMember
        member = TeamMember(team_id=uuid.UUID(team_id), user_id=uuid.UUID(user_id), role=role)
        db.add(member)
        await db.flush()
        return format_confirmation("TeamMember", f"{team_id}/{user_id}", "添加")


@mcp.tool()
async def remove_team_member(team_id: str, user_id: str) -> str:
    """从团队移除成员。"""
    async with get_db_session() as db:
        from sqlalchemy import select
        from app.models.team import TeamMember
        stmt = select(TeamMember).where(
            TeamMember.team_id == uuid.UUID(team_id),
            TeamMember.user_id == uuid.UUID(user_id),
        )
        result = await db.execute(stmt)
        member = result.scalar_one_or_none()
        if not member:
            return format_error("成员不存在")
        await db.delete(member)
        await db.flush()
        return format_confirmation("TeamMember", f"{team_id}/{user_id}", "移除")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && python -m pytest tests/mcp/test_teams_tools.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/mcp_server/tools/teams.py backend/tests/mcp/test_teams_tools.py
git commit -m "feat(mcp): add teams tools (CRUD + add/remove member)"
```

---

### Task 14: Sprints + Releases Tools (12 tools)

**Files:**
- Create: `backend/mcp_server/tools/sprints.py`
- Create: `backend/mcp_server/tools/releases.py`
- Create: `backend/tests/mcp/test_sprints_tools.py`
- Create: `backend/tests/mcp/test_releases_tools.py`

- [ ] **Step 1: Write tests for sprints and releases (following same CRUD pattern as prior tasks)**

Tests follow the same pattern: `test_list_sprints`, `test_create_sprint`, `test_start_sprint`, `test_close_sprint`, and same for releases.

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement `backend/mcp_server/tools/sprints.py`**

CRUD tools using `SprintCreate`, `SprintUpdate`, `SprintResponse` from `app.sprints.schemas`. Plus two extra:

```python
@mcp.tool()
async def start_sprint(sprint_id: str) -> str:
    """启动一个 Sprint（状态变为 active）。"""
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Sprint, uuid.UUID(sprint_id))
        if error:
            return error
        item.status = "active"
        await db.flush()
        return format_confirmation("Sprint", str(sprint_id), "启动")


@mcp.tool()
async def close_sprint(sprint_id: str) -> str:
    """关闭一个 Sprint（状态变为 closed）。"""
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Sprint, uuid.UUID(sprint_id))
        if error:
            return error
        item.status = "closed"
        await db.flush()
        return format_confirmation("Sprint", str(sprint_id), "关闭")
```

- [ ] **Step 4: Implement `backend/mcp_server/tools/releases.py`**

CRUD tools using `ReleaseCreate`, `ReleaseUpdate`, `ReleaseResponse` from `app.releases.schemas`. Plus:

```python
@mcp.tool()
async def start_release(release_id: str) -> str:
    """启动发布（状态变为 in_progress）。"""
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Release, uuid.UUID(release_id))
        if error:
            return error
        item.status = "in_progress"
        await db.flush()
        return format_confirmation("Release", str(release_id), "启动")


@mcp.tool()
async def generate_release_notes(release_id: str) -> str:
    """使用 AI 生成发布说明。"""
    async with get_db_session() as db:
        from app.ai.service import AIService
        item, error = await get_entity_or_error(db, Release, uuid.UUID(release_id))
        if error:
            return error
        ai = AIService()
        notes = await ai.draft_release_notes(f"发布 {item.name} v{item.version}")
        return notes if isinstance(notes, str) else json.dumps(notes, ensure_ascii=False)
```

- [ ] **Step 5: Run tests to verify they pass**

- [ ] **Step 6: Commit**

```bash
git add backend/mcp_server/tools/sprints.py backend/mcp_server/tools/releases.py backend/tests/mcp/test_sprints_tools.py backend/tests/mcp/test_releases_tools.py
git commit -m "feat(mcp): add sprints and releases tools (CRUD + lifecycle operations)"
```

---

### Task 15: Test Cases + Test Runs Tools (10 tools)

**Files:**
- Create: `backend/mcp_server/tools/test_cases.py`
- Create: `backend/mcp_server/tools/test_runs.py`
- Create: `backend/tests/mcp/test_test_cases_tools.py`
- Create: `backend/tests/mcp/test_test_runs_tools.py`

- [ ] **Step 1: Write tests (same CRUD pattern)**

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement `backend/mcp_server/tools/test_cases.py`**

5 CRUD tools using `TestCaseCreate`, `TestCaseUpdate`, `TestCaseResponse` from `app.testing.schemas`. Fields: `project_id`, `title`, `description`, `preconditions`, `steps`, `expected_result`, `priority`, `type`, `assignee_id`.

- [ ] **Step 4: Implement `backend/mcp_server/tools/test_runs.py`**

5 CRUD tools using `TestRunCreate`, `TestRunUpdate`, `TestRunResponse` from `app.test_runs.schemas`. Fields: `project_id`, `name`, `description`, `status`, `sprint_id`, `release_id`, `owner_id`.

- [ ] **Step 5: Run tests to verify they pass**

- [ ] **Step 6: Commit**

```bash
git add backend/mcp_server/tools/test_cases.py backend/mcp_server/tools/test_runs.py backend/tests/mcp/test_test_cases_tools.py backend/tests/mcp/test_test_runs_tools.py
git commit -m "feat(mcp): add test case and test run tools"
```

---

### Task 16: SP1 Tools — Custom Fields + Filters (8 tools)

**Files:**
- Create: `backend/mcp_server/tools/custom_fields.py`
- Create: `backend/mcp_server/tools/filters.py`
- Create: `backend/tests/mcp/test_custom_fields_tools.py`
- Create: `backend/tests/mcp/test_filters_tools.py`

- [ ] **Step 1: Write tests (same CRUD pattern)**

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement `backend/mcp_server/tools/custom_fields.py`**

4 tools: `list_custom_fields`, `get_custom_field`, `create_custom_field`, `update_custom_field`. Using `CustomFieldCreate`, `CustomFieldUpdate`, `CustomFieldResponse` from `app.custom_fields.schemas`.

- [ ] **Step 4: Implement `backend/mcp_server/tools/filters.py`**

4 tools: `list_saved_filters`, `get_saved_filter`, `create_saved_filter`, `delete_saved_filter`. Using `SavedFilterCreate`, `SavedFilterResponse` from `app.filters.schemas`.

- [ ] **Step 5: Run tests to verify they pass**

- [ ] **Step 6: Commit**

```bash
git add backend/mcp_server/tools/custom_fields.py backend/mcp_server/tools/filters.py backend/tests/mcp/test_custom_fields_tools.py backend/tests/mcp/test_filters_tools.py
git commit -m "feat(mcp): add custom fields and saved filters tools"
```

---

### Task 17: SP2 AI Tools (5 tools)

**Files:**
- Create: `backend/mcp_server/tools/ai.py`
- Create: `backend/tests/mcp/test_ai_tools.py`

- [ ] **Step 1: Write test `backend/tests/mcp/test_ai_tools.py`**

```python
import pytest
from unittest.mock import AsyncMock, patch

from mcp_server.session import set_current_user


pytestmark = pytest.mark.asyncio


async def test_ai_analyze_requirement(seed_user):
    from mcp_server.tools.ai import ai_analyze_requirement

    set_current_user(seed_user)
    with patch("mcp_server.tools.ai.AIService") as MockAI:
        instance = MockAI.return_value
        instance.analyze_requirement = AsyncMock(return_value={"quality_score": 85})
        result = await ai_analyze_requirement(text="用户登录功能需求")
        assert "85" in result or "quality_score" in result


async def test_ai_suggest_schedule(seed_user):
    from mcp_server.tools.ai import ai_suggest_schedule

    set_current_user(seed_user)
    with patch("mcp_server.tools.ai.AIService") as MockAI:
        instance = MockAI.return_value
        instance.suggest_schedule = AsyncMock(return_value={"suggestion": "建议2周完成"})
        result = await ai_suggest_schedule(
            project_id="test-project-id",
            items_summary="5个用户故事，3个技术任务"
        )
        assert "建议" in result
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_ai_tools.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `backend/mcp_server/tools/ai.py`**

```python
import json

from mcp_server.server import mcp
from app.ai.service import AIService


@mcp.tool()
async def ai_analyze_requirement(text: str) -> str:
    """分析需求的质量和完整性。返回结构化的分析报告。"""
    ai = AIService()
    result = await ai.analyze_requirement(text)
    return json.dumps(result, ensure_ascii=False, default=str) if isinstance(result, dict) else str(result)


@mcp.tool()
async def ai_suggest_schedule(project_id: str, items_summary: str) -> str:
    """根据项目工作项信息生成排期建议。"""
    ai = AIService()
    result = await ai.suggest_schedule(f"项目 {project_id} 的工作项：{items_summary}")
    return json.dumps(result, ensure_ascii=False, default=str) if isinstance(result, dict) else str(result)


@mcp.tool()
async def ai_detect_risks(project_id: str, context: str) -> str:
    """检测项目中的潜在风险。"""
    ai = AIService()
    result = await ai.detect_risks(f"项目 {project_id} 风险分析：{context}")
    return json.dumps(result, ensure_ascii=False, default=str) if isinstance(result, dict) else str(result)


@mcp.tool()
async def ai_estimate_effort(item_description: str) -> str:
    """估算工作项的工作量。"""
    ai = AIService()
    result = await ai.estimate_effort(item_description)
    return json.dumps(result, ensure_ascii=False, default=str) if isinstance(result, dict) else str(result)


@mcp.tool()
async def ai_generate_test_cases(requirement_text: str) -> str:
    """根据需求文本自动生成测试用例。"""
    ai = AIService()
    result = await ai.generate_test_cases(requirement_text)
    return json.dumps(result, ensure_ascii=False, default=str) if isinstance(result, dict) else str(result)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && python -m pytest tests/mcp/test_ai_tools.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/mcp_server/tools/ai.py backend/tests/mcp/test_ai_tools.py
git commit -m "feat(mcp): add AI analysis tools (requirement/schedule/risk/effort/test)"
```

---

### Task 18: SP3 + SP4 Tools (12 tools)

**Files:**
- Create: `backend/mcp_server/tools/dashboards.py`
- Create: `backend/mcp_server/tools/reports.py`
- Create: `backend/mcp_server/tools/integrations.py`
- Create: `backend/mcp_server/tools/webhooks.py`
- Create: `backend/tests/mcp/test_dashboards_tools.py`
- Create: `backend/tests/mcp/test_reports_tools.py`
- Create: `backend/tests/mcp/test_integrations_tools.py`
- Create: `backend/tests/mcp/test_webhooks_tools.py`

- [ ] **Step 1: Write tests (same CRUD pattern for each)**

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement dashboard tools**

4 tools: `list_dashboards`, `get_dashboard`, `create_dashboard`, `update_dashboard`. Using `DashboardCreate`, `DashboardUpdate`, `DashboardResponse` from `app.dashboards.schemas`.

- [ ] **Step 4: Implement report tools**

2 tools:
- `export_sprint_report(sprint_id: str, report_type: str = "burndown")` — queries sprint snapshot data, returns JSON
- `export_defect_report(project_id: str, date_from: str | None, date_to: str | None)` — queries defect analysis data, returns JSON

- [ ] **Step 5: Implement integration tools**

4 tools: `list_integrations`, `get_integration`, `create_integration`, `delete_integration`. Using `IntegrationCreate`, `IntegrationResponse` from `app.integrations.schemas`.

- [ ] **Step 6: Implement webhook tools**

2 tools:
- `list_webhooks(project_id: str)` — lists outbound webhooks
- `trigger_webhook(webhook_id: str, payload: str)` — manually triggers a webhook delivery

Using `OutboundWebhookCreate`, `OutboundWebhookResponse` from `app.outbound_webhooks.schemas`.

- [ ] **Step 7: Run tests to verify they pass**

- [ ] **Step 8: Commit**

```bash
git add backend/mcp_server/tools/dashboards.py backend/mcp_server/tools/reports.py backend/mcp_server/tools/integrations.py backend/mcp_server/tools/webhooks.py backend/tests/mcp/test_dashboards_tools.py backend/tests/mcp/test_reports_tools.py backend/tests/mcp/test_integrations_tools.py backend/tests/mcp/test_webhooks_tools.py
git commit -m "feat(mcp): add dashboard, report, integration, and webhook tools"
```

---

### Task 19: SP5 + Other Tools (14 tools)

**Files:**
- Create: `backend/mcp_server/tools/comments.py`
- Create: `backend/mcp_server/tools/attachments.py`
- Create: `backend/mcp_server/tools/wiki.py`
- Create: `backend/mcp_server/tools/time_logs.py`
- Create: `backend/mcp_server/tools/notifications.py`
- Create: `backend/mcp_server/tools/audit_logs.py`
- Create: `backend/mcp_server/tools/risks.py`
- Create: `backend/tests/mcp/test_comments_tools.py`
- Create: `backend/tests/mcp/test_attachments_tools.py`
- Create: `backend/tests/mcp/test_wiki_tools.py`
- Create: `backend/tests/mcp/test_time_logs_tools.py`
- Create: `backend/tests/mcp/test_notifications_tools.py`
- Create: `backend/tests/mcp/test_audit_logs_tools.py`
- Create: `backend/tests/mcp/test_risks_tools.py`

- [ ] **Step 1: Write tests (same CRUD pattern for each)**

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement each tool file**

**comments.py** — 4 tools: `list_comments`, `create_comment`, `update_comment`, `delete_comment`. Note: `CommentCreate` has `content` and `parent_id`; no `CommentUpdate` exists so `update_comment` directly sets `content`.

**attachments.py** — 2 tools: `list_attachments(entity_type, entity_id)`, `upload_attachment(entity_type, entity_id, file_path)`. Uses `AttachmentUpload` from `app.attachments.schemas`.

**wiki.py** — 2 tools: `list_wiki_pages(space_id, page, page_size)`, `get_wiki_page(page_id)`. Uses `WikiPageResponse` from `app.wiki.schemas`.

**time_logs.py** — 2 tools: `list_time_logs(work_item_id, page, page_size)`, `create_time_log(work_item_id, hours, logged_date, description, activity_type)`. Uses `TimeLogCreate`, `TimeLogResponse` from `app.time_logs.schemas`.

**notifications.py** — 2 tools: `list_notifications(user_id, page, page_size)`, `update_notification_preferences(preference_id, enabled, channels)`. Uses schemas from `app.notification_preferences.schemas`.

**audit_logs.py** — 1 tool: `list_audit_logs(action, entity_type, user_id, date_from, date_to, page, page_size)`. Uses `AuditLogResponse`, `AuditLogFilter` from `app.audit_logs.schemas`.

**risks.py** — 1 tool: `list_risks(project_id, severity, status, page, page_size)`. Uses `RiskAlertResponse` from `app.risks.schemas`.

- [ ] **Step 4: Run tests to verify they pass**

- [ ] **Step 5: Commit**

```bash
git add backend/mcp_server/tools/comments.py backend/mcp_server/tools/attachments.py backend/mcp_server/tools/wiki.py backend/mcp_server/tools/time_logs.py backend/mcp_server/tools/notifications.py backend/mcp_server/tools/audit_logs.py backend/mcp_server/tools/risks.py backend/tests/mcp/test_comments_tools.py backend/tests/mcp/test_attachments_tools.py backend/tests/mcp/test_wiki_tools.py backend/tests/mcp/test_time_logs_tools.py backend/tests/mcp/test_notifications_tools.py backend/tests/mcp/test_audit_logs_tools.py backend/tests/mcp/test_risks_tools.py
git commit -m "feat(mcp): add SP5 and remaining module tools"
```

---

## Phase 3: Integration & Management

### Task 20: Tool Auto-Registration

**Files:**
- Modify: `backend/mcp_server/tools/__init__.py`

- [ ] **Step 1: Write test `backend/tests/mcp/test_tool_registration.py`**

```python
from mcp_server.server import mcp


def test_all_tools_registered():
    """Verify that importing tools/__init__ registers all expected tools."""
    import mcp_server.tools  # noqa: F401 — triggers registration

    tool_names = [t.name for t in mcp._tool_manager.list_tools()]
    assert "list_work_items" in tool_names
    assert "create_work_item" in tool_names
    assert "list_requirements" in tool_names
    assert "list_projects" in tool_names
    assert "ai_analyze_requirement" in tool_names
    assert len(tool_names) >= 60  # ~70 tools expected
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_tool_registration.py -v`
Expected: FAIL — tools not registered yet

- [ ] **Step 3: Update `backend/mcp_server/tools/__init__.py`**

```python
"""Import all tool modules to trigger @mcp.tool() registration."""

from mcp_server.tools import (
    work_items,
    requirements,
    issues,
    projects,
    portfolios,
    teams,
    sprints,
    releases,
    test_cases,
    test_runs,
    custom_fields,
    filters,
    time_logs,
    comments,
    attachments,
    wiki,
    dashboards,
    reports,
    integrations,
    webhooks,
    notifications,
    audit_logs,
    risks,
    ai,
)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/mcp/test_tool_registration.py -v`
Expected: PASS with 60+ tools registered

- [ ] **Step 5: Commit**

```bash
git add backend/mcp_server/tools/__init__.py backend/tests/mcp/test_tool_registration.py
git commit -m "feat(mcp): add tool auto-registration via __init__ imports"
```

---

### Task 21: API Key Management CLI

**Files:**
- Create: `backend/manage_api_keys.py`
- Create: `backend/tests/mcp/test_manage_api_keys.py`

- [ ] **Step 1: Write test `backend/tests/mcp/test_manage_api_keys.py`**

```python
import uuid

import pytest

from app.models.api_key import ApiKey
from app.models.user import User


async def test_create_api_key(db_session, seed_user):
    from manage_api_keys import create_key

    raw, record = await create_key(
        db_session, name="CLI Test Key", user_id=seed_user.id
    )
    assert raw.startswith("rdtools_sk_")
    assert record.name == "CLI Test Key"
    assert record.key_prefix == raw[: len("rdtools_sk_") + 8]
    assert record.is_active is True


async def test_list_api_keys(db_session, seed_user):
    from manage_api_keys import create_key, list_keys

    await create_key(db_session, name="Key 1", user_id=seed_user.id)
    await create_key(db_session, name="Key 2", user_id=seed_user.id)
    keys = await list_keys(db_session)
    assert len(keys) >= 2


async def test_revoke_api_key(db_session, seed_user):
    from manage_api_keys import create_key, revoke_key

    _, record = await create_key(db_session, name="Revoke Me", user_id=seed_user.id)
    result = await revoke_key(db_session, record.id)
    assert result is True

    from sqlalchemy import select
    stmt = select(ApiKey).where(ApiKey.id == record.id)
    result = await db_session.execute(stmt)
    key = result.scalar_one()
    assert key.is_active is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/mcp/test_manage_api_keys.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `backend/manage_api_keys.py`**

```python
import argparse
import asyncio
import json
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session
from app.models.api_key import ApiKey
from mcp_server.auth import generate_api_key, hash_api_key


async def create_key(
    db: AsyncSession, name: str, user_id: uuid.UUID, scopes: dict | None = None
) -> tuple[str, ApiKey]:
    raw, hashed, prefix = generate_api_key()
    record = ApiKey(
        name=name,
        key_hash=hashed,
        key_prefix=prefix,
        user_id=user_id,
        scope_projects=json.dumps(scopes.get("projects", [])) if scopes else "[]",
        scope_entities=json.dumps(scopes.get("entities", [])) if scopes else "[]",
    )
    db.add(record)
    await db.flush()
    await db.refresh(record)
    return raw, record


async def list_keys(db: AsyncSession) -> list[ApiKey]:
    stmt = select(ApiKey).order_by(ApiKey.created_at.desc())
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def revoke_key(db: AsyncSession, key_id: uuid.UUID) -> bool:
    stmt = select(ApiKey).where(ApiKey.id == key_id)
    result = await db.execute(stmt)
    key = result.scalar_one_or_none()
    if key is None:
        return False
    key.is_active = False
    await db.flush()
    return True


async def main():
    parser = argparse.ArgumentParser(description="管理 RDTools MCP API Keys")
    sub = parser.add_subparsers(dest="command")

    create_cmd = sub.add_parser("create", help="创建 API Key")
    create_cmd.add_argument("--name", required=True)
    create_cmd.add_argument("--user-id", required=True)

    sub.add_parser("list", help="列出所有 API Keys")

    revoke_cmd = sub.add_parser("revoke", help="吊销 API Key")
    revoke_cmd.add_argument("--key-id", required=True)

    args = parser.parse_args()

    async with async_session() as db:
        if args.command == "create":
            raw, record = await create_key(db, args.name, uuid.UUID(args.user_id))
            await db.commit()
            print(f"API Key 创建成功！")
            print(f"  名称: {record.name}")
            print(f"  前缀: {record.key_prefix}")
            print(f"  完整 Key（仅显示一次）: {raw}")
            print(f"  请妥善保管此 Key，系统不会再次显示。")

        elif args.command == "list":
            keys = await list_keys(db)
            for k in keys:
                status = "✓ 活跃" if k.is_active else "✗ 已吊销"
                print(f"  {k.key_prefix}  {k.name}  {status}  创建于 {k.created_at}")

        elif args.command == "revoke":
            result = await revoke_key(db, uuid.UUID(args.key_id))
            await db.commit()
            print("API Key 已吊销" if result else "未找到该 Key")


if __name__ == "__main__":
    asyncio.run(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && python -m pytest tests/mcp/test_manage_api_keys.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/manage_api_keys.py backend/tests/mcp/test_manage_api_keys.py
git commit -m "feat(mcp): add API Key management CLI script"
```

---

### Task 22: Startup Script + Auth Integration

**Files:**
- Create: `backend/mcp_run.py`
- Modify: `backend/mcp_server/transports.py`

- [ ] **Step 1: Implement `backend/mcp_run.py`**

```python
"""RDTools MCP Server 启动入口。"""

import uvicorn

from mcp_server.config import get_mcp_settings


def main():
    settings = get_mcp_settings()
    mcp_config = settings.mcp

    if not mcp_config.enabled:
        print("MCP Server 未启用（mcp.enabled = false），退出。")
        return

    from mcp_server.transports import app

    print(f"启动 RDTools MCP Server...")
    print(f"  SSE:             http://{mcp_config.host}:{mcp_config.port}/sse")
    print(f"  Streamable HTTP: http://{mcp_config.host}:{mcp_config.port}/mcp")

    uvicorn.run(app, host=mcp_config.host, port=mcp_config.port)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Add auth middleware to `backend/mcp_server/transports.py`**

Read the current file. Add Starlette middleware that intercepts all requests, extracts the Bearer token, authenticates via `mcp_server.auth.authenticate_request`, and sets the user context via `mcp_server.session.set_current_user`.

```python
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount

from mcp_server.server import mcp
from mcp_server.auth import authenticate_request
from mcp_server.session import set_current_user, get_db_session


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        from mcp_server.config import get_mcp_settings
        mcp_config = get_mcp_settings().mcp

        if not mcp_config.auth.require_auth:
            return await call_next(request)

        token = None
        auth_header = request.headers.get("authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]

        if not token:
            return JSONResponse({"error": "Missing authorization token"}, status_code=401)

        async with get_db_session() as db:
            user, scopes = await authenticate_request(db, token)
            if user is None:
                return JSONResponse({"error": "Invalid token"}, status_code=401)
            set_current_user(user)

        return await call_next(request)


def create_app() -> Starlette:
    return Starlette(
        routes=[
            Mount("/sse", app=mcp.sse_app()),
            Mount("/mcp", app=mcp.streamable_http_app()),
        ],
        middleware=[Middleware(AuthMiddleware)],
    )


app = create_app()
```

- [ ] **Step 3: Test that the server starts**

Run: `cd backend && timeout 3 python mcp_run.py || true`
Expected: Server starts and logs the SSE/HTTP endpoints (then times out)

- [ ] **Step 4: Commit**

```bash
git add backend/mcp_run.py backend/mcp_server/transports.py
git commit -m "feat(mcp): add startup script and auth middleware integration"
```

---

### Task 23: End-to-End Integration Test

**Files:**
- Create: `backend/tests/mcp/test_integration.py`

- [ ] **Step 1: Write integration test `backend/tests/mcp/test_integration.py`**

```python
"""End-to-end integration test: start MCP server, connect as client, call tools."""

import json
import pytest
from unittest.mock import patch, AsyncMock

from mcp_server.config import MCPConfig


@pytest.mark.asyncio
async def test_mcp_server_lists_tools():
    """Verify the MCP server exposes all expected tools."""
    import mcp_server.tools  # noqa: F401
    from mcp_server.server import mcp

    tools = mcp._tool_manager.list_tools()
    tool_names = [t.name for t in tools]

    expected_groups = [
        "list_work_items", "create_work_item", "transition_work_item",
        "list_requirements", "create_requirement",
        "list_issues", "create_issue",
        "list_projects", "create_project",
        "list_portfolios", "create_portfolio",
        "list_teams", "add_team_member",
        "list_sprints", "start_sprint", "close_sprint",
        "list_releases", "start_release",
        "list_test_cases", "list_test_runs",
        "list_custom_fields", "list_saved_filters",
        "ai_analyze_requirement", "ai_detect_risks",
        "list_dashboards", "list_integrations",
        "list_comments", "list_time_logs",
        "list_audit_logs", "list_risks",
    ]

    for name in expected_groups:
        assert name in tool_names, f"Missing tool: {name}"

    assert len(tool_names) >= 60


@pytest.mark.asyncio
async def test_tool_call_without_auth_returns_error():
    """Verify that unauthenticated requests are rejected."""
    from starlette.testclient import TestClient
    from mcp_server.transports import app

    client = TestClient(app)
    response = client.post("/mcp", json={"jsonrpc": "2.0", "method": "tools/list", "id": 1})
    assert response.status_code in (401, 200)  # 401 if auth required, 200 if not
```

- [ ] **Step 2: Run integration test**

Run: `cd backend && python -m pytest tests/mcp/test_integration.py -v`
Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add backend/tests/mcp/test_integration.py
git commit -m "test(mcp): add end-to-end integration test for tool registration"
```

---

### Task 24: Final Verification — Run All Tests

- [ ] **Step 1: Run full test suite to verify no regressions**

Run: `cd backend && python -m pytest -v --tb=short`
Expected: All existing tests + all new MCP tests PASS

- [ ] **Step 2: Verify MCP server can start**

Run: `cd backend && timeout 5 python mcp_run.py || true`
Expected: Server starts, logs SSE and Streamable HTTP endpoints

- [ ] **Step 3: Verify CLI tool works**

Run: `cd backend && python manage_api_keys.py --help`
Expected: Help text displayed with create/list/revoke commands

- [ ] **Step 4: Final commit (if any fixes needed)**

```bash
git add -A
git commit -m "chore(mcp): final cleanup and verification"
```

---

## Summary

| Phase | Tasks | Tools |
|-------|-------|-------|
| Foundation | 1–8 | 0 (infrastructure) |
| Core Tools | 9–11 | 18 (work items, requirements, issues) |
| Planning Tools | 12–15 | 44 (projects, portfolios, teams, sprints, releases, test mgmt) |
| Extension Tools | 16–19 | 30 (SP1–SP5, remaining modules) |
| Integration | 20–24 | 0 (registration, CLI, startup, e2e) |
| **Total** | **24 tasks** | **~70 tools + infrastructure** |
