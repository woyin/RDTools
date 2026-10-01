# 执行者地基（Actor Foundation）实施计划

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 落地 spec `docs/superpowers/specs/2026-09-02-actor-foundation-design.md`：agent 成为一等执行者（用户行）、认证边界、run↔工作项追溯、actor 标注、AI 采纳台账。

**Architecture:** `users` 表加 `user_kind`/`agent_name` 两列承载 agent 身份（复用成员/权限/指派机制）；`coding_agent_runs.work_item_id` 补齐证据链；`kanban_card_moves`/`audit_logs` 加 `actor_type`；新表 `ai_decision_events` 作 append-only 采纳台账。全部为一次 Alembic 迁移（0023）内的增量变更。

**Tech Stack:** Python 3.14 / FastAPI / SQLAlchemy 2.0 async / Alembic / pytest-asyncio / SQLite(测试) + PostgreSQL(生产)。

---

## 执行者须知（已核实的事实锚点）

- 后端命令一律 `cd backend && uv run --extra dev ...`（见 README）。
- 测试夹具：`backend/tests/conftest.py` 提供 `db_session`（内存 SQLite + `create_all`）、`seed_user`、`seed_project`（owner=seed_user，能通过 `ensure_project_permission`）、`app_client`（覆盖 `get_db`/`get_current_user`）。API 测试用 `httpx.AsyncClient(transport=ASGITransport(app=app_client), base_url="http://testserver")`，见 `tests/test_sprints_api.py:13-15`。
- Alembic 当前唯一 head：`20260812_0022`；迁移命名 `YYYYMMDD_NNNN_说明.py`；新迁移 revision=`20260902_0023`，down_revision=`20260812_0022`。
- `login` 在 `backend/app/auth/router.py:47-75`；OAuth 汇合点 `match_or_create_user` 在 `backend/app/auth/oauth_helpers.py:54-92`。
- agent 行 `hashed_password=None`，历史逻辑本就 401；本计划的显式守卫目的是**审计阻断尝试**并挡 OAuth 路径。
- `SmartAssignmentRequest.team_members` 由调用方传入（`app/ai/router.py:415-424`），后端不查询用户表——指派候选过滤不在本计划范围（spec §5 已记录）。
- `CodingAgentRun.project_id`/`user_id` 为裸 GUID（无 FK）；新列 `work_item_id` 按 spec 带 FK（`ondelete="SET NULL"`）。
- 工作树里有用户未提交的前端改动：**提交时只 `git add` 本计划明确列出的文件**。

## 文件结构总览

| 动作 | 文件 | 职责 |
|---|---|---|
| 修改 | `backend/app/models/user.py` | `UserKind`、`user_kind`/`agent_name` 列、`actor_type` 属性 |
| 修改 | `backend/app/models/coding_agent_run.py` | `work_item_id` 列 |
| 修改 | `backend/app/models/lean_kanban.py` | `KanbanCardMove.actor_type` 列 |
| 修改 | `backend/app/models/audit_log.py` | `AuditLog.actor_type` 列 |
| 创建 | `backend/app/core/actor.py` | `ActorType` 枚举（human/agent/system） |
| 创建 | `backend/app/models/ai_decision.py` | `AIDecisionEvent` + `AIDecisionType` |
| 修改 | `backend/app/models/__init__.py` | 注册新模型 |
| 创建 | `backend/alembic/versions/20260902_0023_actor_foundation.py` | 一次迁移 |
| 修改 | `backend/app/auth/router.py` | login 的 agent 守卫 + 审计 |
| 修改 | `backend/app/auth/oauth_helpers.py` | OAuth 匹配的 agent 守卫 |
| 修改 | `backend/app/sprints/router.py` | agent 指派成员校验 |
| 修改 | `backend/app/work_items/router.py` | owner 仅人类守卫；新增运行列表端点 |
| 修改 | `backend/app/projects/service.py` | run 启动透传/校验 `work_item_id`；概览成员数仅计人类 |
| 修改 | `backend/app/code_agent/service.py` | `start_run` 接受并持久化 `work_item_id` |
| 修改 | `backend/app/code_agent/schemas.py` | `CodingAgentRunResponse.work_item_id` |
| 修改 | `backend/app/audit_logs/service.py` | `log_action` 支持 `actor_type` |
| 修改 | `backend/app/lean_kanban/service.py` | `move_card` 写入 `actor_type` |
| 创建 | `backend/app/ai/decisions.py` | 台账写入/查询/聚合服务 |
| 修改 | `backend/app/teams/schemas.py`、`backend/app/teams/router.py` | `MemberResponse.user_kind` |
| 创建 | `backend/tests/test_actor_models.py` 等下述 8 个测试文件 | 各任务 TDD 测试 |

---

### Task 1: UserKind 枚举 + agent 身份列 + actor_type 属性

**Files:**
- Create: `backend/tests/test_actor_models.py`
- Modify: `backend/app/models/user.py`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_actor_models.py`：

```python
"""Actor foundation model tests: user kinds, run linkage, actor typing, ledger."""
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User, UserKind


@pytest.mark.asyncio
async def test_user_kind_defaults_to_human(db_session: AsyncSession):
    user = User(
        username=f"u-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(user)
    await db_session.flush()

    assert user.user_kind == UserKind.human.value
    assert user.agent_name is None
    assert user.actor_type == "human"


@pytest.mark.asyncio
async def test_agent_user_row_has_agent_actor_type(db_session: AsyncSession):
    agent = User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@agents.rdtools.local",
        user_kind=UserKind.agent.value,
        agent_name="claude-code",
    )
    db_session.add(agent)
    await db_session.flush()

    assert agent.user_kind == UserKind.agent.value
    assert agent.agent_name == "claude-code"
    assert agent.actor_type == "agent"
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run --extra dev pytest tests/test_actor_models.py -v`
Expected: FAIL（`ImportError: cannot import name 'UserKind'`）

- [ ] **Step 3: 实现模型变更**

`backend/app/models/user.py`：在 `UserRole` 类（第 18-22 行）之后新增：

```python
class UserKind(str, enum.Enum):
    """Executor identity class: humans sign in interactively; agents are scheduled workers."""

    human = "human"
    agent = "agent"
```

在 `external_id` 列（第 35-37 行）之后、`owned_projects`（第 46 行）之前插入：

```python
    # Executor identity (hybrid human-agent teams, spec 2026-09-02):
    # agent rows are scheduled workers without interactive login.
    user_kind: Mapped[str] = mapped_column(
        String(20), default=UserKind.human.value, nullable=False, index=True
    )
    agent_name: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
```

在 `password_history`（第 44 行）之后、`owned_projects` 之前插入：

```python
    @property
    def actor_type(self) -> str:
        """Governance event executor label: ``human`` or ``agent``."""
        return UserKind.agent.value if self.user_kind == UserKind.agent.value else "human"
```

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && uv run --extra dev pytest tests/test_actor_models.py -v`
Expected: 2 passed

- [ ] **Step 5: 提交**

```bash
cd backend && git add app/models/user.py tests/test_actor_models.py && git commit -m "feat: add user_kind and agent_name identity columns for agent executors"
```

---

### Task 2: ActorType、run 关联列、actor 标注列、AI 决策台账模型

**Files:**
- Create: `backend/app/core/actor.py`
- Create: `backend/app/models/ai_decision.py`
- Modify: `backend/app/models/coding_agent_run.py:41` 之后
- Modify: `backend/app/models/lean_kanban.py:100-102` 之后
- Modify: `backend/app/models/audit_log.py:32-34` 之后
- Modify: `backend/app/models/__init__.py:10` 之后
- Modify: `backend/tests/test_actor_models.py`（追加）

- [ ] **Step 1: 追加失败测试**

在 `backend/tests/test_actor_models.py` 末尾追加：

```python
@pytest.mark.asyncio
async def test_agent_run_links_to_work_item(db_session: AsyncSession, seed_project):
    from app.models.coding_agent_run import CodingAgentRun
    from app.models.work_item import WorkItem

    work_item = WorkItem(title="Linked item", project_id=seed_project.id)
    db_session.add(work_item)
    await db_session.flush()

    run = CodingAgentRun(
        project_id=seed_project.id,
        user_id=seed_project.owner_id,
        agent_name="claude-code",
        prompt="fix bug",
        workspace_path="/tmp/ws",
        work_item_id=work_item.id,
    )
    db_session.add(run)
    await db_session.flush()

    assert run.work_item_id == work_item.id


@pytest.mark.asyncio
async def test_card_move_and_audit_default_actor_type(db_session: AsyncSession, seed_user):
    from app.models.audit_log import AuditLog
    from app.models.lean_kanban import KanbanCardMove

    move = KanbanCardMove(
        board_id=uuid.uuid4(),
        work_item_id=uuid.uuid4(),
        to_column="done",
        moved_by_id=seed_user.id,
    )
    entry = AuditLog(action="probe", entity_type="work_item")
    db_session.add_all([move, entry])
    await db_session.flush()

    assert move.actor_type == "human"
    assert entry.actor_type == "human"


@pytest.mark.asyncio
async def test_ai_decision_event_roundtrip(db_session: AsyncSession, seed_user):
    from app.models.ai_decision import AIDecisionEvent, AIDecisionType

    event = AIDecisionEvent(
        subject_type="schedule_suggestion",
        subject_id=uuid.uuid4(),
        decision=AIDecisionType.accepted.value,
        user_id=seed_user.id,
    )
    db_session.add(event)
    await db_session.flush()

    assert event.decision == "accepted"
    assert event.decided_at is not None
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run --extra dev pytest tests/test_actor_models.py -v`
Expected: 新增 3 个 FAIL（无 `work_item_id`/`actor_type` 属性、`ai_decision` 模块不存在）

- [ ] **Step 3: 实现**

创建 `backend/app/core/actor.py`：

```python
"""Actor typing shared by governance events (card moves, audit, decisions)."""
import enum


class ActorType(str, enum.Enum):
    """Who executed a governance-relevant action."""

    human = "human"
    agent = "agent"
    system = "system"
```

创建 `backend/app/models/ai_decision.py`：

```python
"""AI decision ledger — append-only record of human decisions on AI outputs."""
from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID


class AIDecisionType(str, enum.Enum):
    accepted = "accepted"
    rejected = "rejected"
    modified = "modified"


class AIDecisionEvent(Base):
    """Append-only adoption ledger (no updated_at, mirrors AuditLog).

    Per-table ``accepted`` flags stay operational state; this ledger is the
    cross-type aggregation source for retro metrics and prompt tuning.
    """

    __tablename__ = "ai_decision_events"

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid.uuid4)
    subject_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    subject_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False, index=True
    )
```

`backend/app/models/coding_agent_run.py`：在 `user_id`（第 41 行）之后插入：

```python
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
```

`backend/app/models/lean_kanban.py`：文件头部 import 区加入 `from app.core.actor import ActorType`；在 `KanbanCardMove.moved_by_id`（第 100-102 行）之后插入：

```python
    actor_type: Mapped[str] = mapped_column(
        String(20),
        default=ActorType.human.value,
        server_default=ActorType.human.value,
        nullable=False,
    )
```

`backend/app/models/audit_log.py`：import 区加入 `from app.core.actor import ActorType`；在 `created_at`（第 32-34 行）之后插入：

```python
    actor_type: Mapped[str] = mapped_column(
        String(20),
        server_default=ActorType.human.value,
        nullable=False,
    )
```

`backend/app/models/__init__.py`：在第 10 行 `from app.models.ai_schedule import AIScheduleSuggestion` 之前插入：

```python
from app.models.ai_decision import AIDecisionEvent, AIDecisionType
```

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && uv run --extra dev pytest tests/test_actor_models.py -v`
Expected: 5 passed

- [ ] **Step 5: 提交**

```bash
cd backend && git add app/core/actor.py app/models/ai_decision.py app/models/coding_agent_run.py app/models/lean_kanban.py app/models/audit_log.py app/models/__init__.py tests/test_actor_models.py && git commit -m "feat: add run-workitem linkage, actor_type columns and AI decision ledger model"
```

---

### Task 3: Alembic 迁移 0023 + 迁移集成测试

**Files:**
- Create: `backend/alembic/versions/20260902_0023_actor_foundation.py`
- Create: `backend/tests/test_actor_foundation_migration.py`

- [ ] **Step 1: 写迁移集成测试**

创建 `backend/tests/test_actor_foundation_migration.py`（沿用 `tests/test_ai_schedule_migration.py` 的子进程模式）：

```python
"""Integration tests for the actor foundation schema migration."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _alembic(db_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["RDTOOLS_DATABASE__URL"] = f"sqlite+aiosqlite:///{db_path}"
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _columns(db_path: Path, table: str) -> set[str]:
    with sqlite3.connect(db_path) as connection:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def test_upgrade_head_creates_actor_foundation_schema(tmp_path: Path):
    db_path = tmp_path / "rdtools.db"
    run = _alembic(db_path, "upgrade", "head")
    assert run.returncode == 0, run.stderr

    assert {"user_kind", "agent_name"} <= _columns(db_path, "users")
    assert "work_item_id" in _columns(db_path, "coding_agent_runs")
    assert "actor_type" in _columns(db_path, "kanban_card_moves")
    assert "actor_type" in _columns(db_path, "audit_logs")
    assert {
        "id", "subject_type", "subject_id", "decision", "user_id", "note", "decided_at",
    } <= _columns(db_path, "ai_decision_events")


def test_upgrade_head_is_alembic_check_clean(tmp_path: Path):
    db_path = tmp_path / "rdtools.db"
    assert _alembic(db_path, "upgrade", "head").returncode == 0
    check = _alembic(db_path, "check")
    assert check.returncode == 0, check.stdout + check.stderr
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run --extra dev pytest tests/test_actor_foundation_migration.py -v`
Expected: FAIL（缺列；`ai_decision_events` 表不存在）

- [ ] **Step 3: 写迁移**

创建 `backend/alembic/versions/20260902_0023_actor_foundation.py`：

```python
"""actor foundation

Revision ID: 20260902_0023
Revises: 20260812_0022
Create Date: 2026-09-02 00:00:00.000000

Actor foundation for hybrid human-agent teams (spec 2026-09-02):
- users.user_kind / users.agent_name      agent identity on user rows
- coding_agent_runs.work_item_id          delivery evidence chain (FK, SET NULL)
- kanban_card_moves.actor_type            executor typing for flow metrics
- audit_logs.actor_type                   executor typing for governance audit
- ai_decision_events                      append-only AI adoption ledger
"""
from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "20260902_0023"
down_revision = "20260812_0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("user_kind", sa.String(length=20), server_default="human", nullable=False)
        )
        batch.add_column(sa.Column("agent_name", sa.String(length=100), nullable=True))
        batch.create_index("ix_users_user_kind", ["user_kind"])
        batch.create_unique_constraint("uq_users_agent_name", ["agent_name"])

    with op.batch_alter_table("coding_agent_runs") as batch:
        batch.add_column(sa.Column("work_item_id", GUID(), nullable=True))
        batch.create_index("ix_coding_agent_runs_work_item_id", ["work_item_id"])
        batch.create_foreign_key(
            "fk_coding_agent_runs_work_item_id",
            "work_items",
            ["work_item_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("kanban_card_moves") as batch:
        batch.add_column(
            sa.Column("actor_type", sa.String(length=20), server_default="human", nullable=False)
        )

    with op.batch_alter_table("audit_logs") as batch:
        batch.add_column(
            sa.Column("actor_type", sa.String(length=20), server_default="human", nullable=False)
        )

    op.create_table(
        "ai_decision_events",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("subject_type", sa.String(length=50), nullable=False),
        sa.Column("subject_id", GUID(), nullable=False),
        sa.Column("decision", sa.String(length=20), nullable=False),
        sa.Column("user_id", GUID(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_decision_events_subject_type", "ai_decision_events", ["subject_type"])
    op.create_index("ix_ai_decision_events_subject_id", "ai_decision_events", ["subject_id"])
    op.create_index("ix_ai_decision_events_user_id", "ai_decision_events", ["user_id"])
    op.create_index("ix_ai_decision_events_decided_at", "ai_decision_events", ["decided_at"])


def downgrade() -> None:
    op.drop_index("ix_ai_decision_events_decided_at", table_name="ai_decision_events")
    op.drop_index("ix_ai_decision_events_user_id", table_name="ai_decision_events")
    op.drop_index("ix_ai_decision_events_subject_id", table_name="ai_decision_events")
    op.drop_index("ix_ai_decision_events_subject_type", table_name="ai_decision_events")
    op.drop_table("ai_decision_events")

    with op.batch_alter_table("audit_logs") as batch:
        batch.drop_column("actor_type")
    with op.batch_alter_table("kanban_card_moves") as batch:
        batch.drop_column("actor_type")
    with op.batch_alter_table("coding_agent_runs") as batch:
        batch.drop_foreign_key("fk_coding_agent_runs_work_item_id")
        batch.drop_index("ix_coding_agent_runs_work_item_id")
        batch.drop_column("work_item_id")
    with op.batch_alter_table("users") as batch:
        batch.drop_unique_constraint("uq_users_agent_name")
        batch.drop_index("ix_users_user_kind")
        batch.drop_column("agent_name")
        batch.drop_column("user_kind")
```

- [ ] **Step 4: 运行测试与迁移链校验**

Run: `cd backend && uv run --extra dev pytest tests/test_actor_foundation_migration.py tests/test_actor_models.py -v`
Expected: 全部 passed（含 `alembic check` schema 漂移检查）

- [ ] **Step 5: 提交**

```bash
cd backend && git add alembic/versions/20260902_0023_actor_foundation.py tests/test_actor_foundation_migration.py && git commit -m "feat: add actor foundation migration 0023"
```

---

### Task 4: 认证边界 —— login 显式阻断 + OAuth 匹配守卫

**Files:**
- Create: `backend/tests/test_agent_auth_boundary.py`
- Modify: `backend/app/auth/router.py:49-55`
- Modify: `backend/app/auth/oauth_helpers.py:61-65`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_agent_auth_boundary.py`：

```python
"""Agent identity must never obtain an interactive session."""
import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.oauth_helpers import match_or_create_user
from app.models.audit_log import AuditLog
from app.models.user import User, UserKind


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


def _agent_row() -> User:
    return User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@agents.rdtools.local",
        user_kind=UserKind.agent.value,
        agent_name="claude-code",
    )


@pytest.mark.asyncio
async def test_agent_row_cannot_password_login_and_attempt_is_audited(
    db_session: AsyncSession, app_client
):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/auth/login",
            json={"username": agent.username, "password": "whatever"},
        )
    assert r.status_code == 401

    entries = (
        (await db_session.execute(
            select(AuditLog).where(AuditLog.action == "auth.agent_login_blocked")
        ))
        .scalars()
        .all()
    )
    assert len(entries) == 1
    assert str(entries[0].user_id) == str(agent.id)


@pytest.mark.asyncio
async def test_oauth_match_rejects_agent_row(db_session: AsyncSession):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    with pytest.raises(Exception) as exc_info:  # noqa: B017 - HTTPException raised
        await match_or_create_user(
            db_session, email=agent.email, username="attacker", provider="github"
        )
    assert getattr(exc_info.value, "status_code", None) == 403


@pytest.mark.asyncio
async def test_oauth_match_still_creates_human_users(db_session: AsyncSession):
    email = f"{uuid.uuid4().hex[:8]}@example.test"
    user = await match_or_create_user(
        db_session, email=email, username="human_oauth", provider="github"
    )
    assert user.user_kind == UserKind.human.value
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run --extra dev pytest tests/test_agent_auth_boundary.py -v`
Expected: 第 1 个 FAIL（登录 401 但无审计记录）；第 2 个 FAIL（返回了 agent 行未拒绝）；第 3 个 PASS

- [ ] **Step 3: 实现**

`backend/app/auth/router.py`：import 区加入：

```python
from app.audit_logs.service import AuditService
from app.models.user import User, UserKind
```

（若 `User`/`UserKind` 已在 import 中则合并，勿重复。）`login` 内，将第 49-55 行：

```python
    result = await db.execute(select(User).where(User.username == request.username))
    user = result.scalar_one_or_none()

    if not user or not user.hashed_password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误"
        )
```

改为：

```python
    result = await db.execute(select(User).where(User.username == request.username))
    user = result.scalar_one_or_none()

    if user is not None and user.user_kind == UserKind.agent.value:
        await AuditService.log_action(
            db,
            user_id=user.id,
            action="auth.agent_login_blocked",
            entity_type="user",
            entity_id=str(user.id),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误"
        )
    if not user or not user.hashed_password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误"
        )
```

`backend/app/auth/oauth_helpers.py`：import 区加入：

```python
from fastapi import HTTPException, status

from app.models.user import User, UserKind
```

（`User` 已存在则合并。）`match_or_create_user` 中，将第 64-65 行：

```python
    if user:
        return user
```

改为：

```python
    if user is not None:
        if user.user_kind == UserKind.agent.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Agent 身份不能通过 OAuth 登录",
            )
        return user
```

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && uv run --extra dev pytest tests/test_agent_auth_boundary.py tests/test_agent_slice_e2e.py -v`
Expected: 全部 passed（含既有 auth 相关回归）

- [ ] **Step 5: 提交**

```bash
cd backend && git add app/auth/router.py app/auth/oauth_helpers.py tests/test_agent_auth_boundary.py && git commit -m "feat: block interactive login for agent identities with audit trail"
```

---

### Task 5: Sprint 指派接受 agent（成员校验）

**Files:**
- Create: `backend/tests/test_sprint_agent_assignee.py`
- Modify: `backend/app/sprints/router.py`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_sprint_agent_assignee.py`：

```python
"""Sprint item assignment must accept agent executors with membership checks."""
import uuid

import httpx
import pytest

from app.models.team import ProjectMember
from app.models.user import User, UserKind


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


def _agent_row() -> User:
    return User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@agents.rdtools.local",
        user_kind=UserKind.agent.value,
        agent_name="claude-code",
    )


async def _make_sprint(c: httpx.AsyncClient, project_id: str) -> str:
    r = await c.post(
        "/api/v1/sprints/", json={"project_id": project_id, "name": "Agent sprint"}
    )
    assert r.status_code == 201
    return r.json()["id"]


@pytest.mark.asyncio
async def test_agent_project_member_can_be_assigned(db_session, app_client, seed_project):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=seed_project.id, user_id=agent.id))
    await db_session.flush()

    async with await _client(app_client) as c:
        sid = await _make_sprint(c, str(seed_project.id))
        r = await c.post(
            f"/api/v1/sprints/{sid}/items",
            json={"title": "Agent task", "assignee_id": str(agent.id)},
        )
    assert r.status_code == 201
    assert r.json()["assignee_id"] == str(agent.id)


@pytest.mark.asyncio
async def test_non_member_agent_assignment_rejected(db_session, app_client, seed_project):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    async with await _client(app_client) as c:
        sid = await _make_sprint(c, str(seed_project.id))
        r = await c.post(
            f"/api/v1/sprints/{sid}/items",
            json={"title": "Agent task", "assignee_id": str(agent.id)},
        )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_assignee_update_validates_agent_membership(db_session, app_client, seed_project):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    async with await _client(app_client) as c:
        sid = await _make_sprint(c, str(seed_project.id))
        r = await c.post(f"/api/v1/sprints/{sid}/items", json={"title": "T"})
        item_id = r.json()["id"]
        r2 = await c.put(
            f"/api/v1/sprints/{sid}/items/{item_id}",
            json={"assignee_id": str(agent.id)},
        )
    assert r2.status_code == 400


@pytest.mark.asyncio
async def test_human_assignee_behaviour_unchanged(db_session, app_client, seed_project, seed_user):
    async with await _client(app_client) as c:
        sid = await _make_sprint(c, str(seed_project.id))
        r = await c.post(
            f"/api/v1/sprints/{sid}/items",
            json={"title": "Human task", "assignee_id": str(seed_user.id)},
        )
    assert r.status_code == 201
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run --extra dev pytest tests/test_sprint_agent_assignee.py -v`
Expected: 前三个 FAIL（无校验，返回 201）、第四个 PASS

- [ ] **Step 3: 实现**

`backend/app/sprints/router.py`：import 区加入（与既有 import 合并，勿重复）：

```python
from app.models.team import ProjectMember
from app.models.user import User, UserKind
```

在 `# --- Sprint Items ---`（第 132 行）之前插入：

```python
async def _validate_agent_assignee(
    db: AsyncSession, project_id: uuid.UUID, assignee_id: uuid.UUID | None
) -> None:
    """Agent assignees must be agent-kind users and project members.

    Human assignees keep the historical no-validation behaviour.
    """
    if assignee_id is None:
        return
    user = await db.get(User, assignee_id)
    if user is None or user.user_kind != UserKind.agent.value:
        return
    member = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == assignee_id,
        )
    )
    if member.scalar_one_or_none() is None:
        raise HTTPException(status_code=400, detail="Agent 指派对象必须是项目成员")
```

`add_sprint_item` 中，在 `item = SprintItem(sprint_id=sprint_id, **data.model_dump())`（第 151 行）之前插入：

```python
    await _validate_agent_assignee(db, sprint.project_id, data.assignee_id)
```

`update_sprint_item` 中，在 `update_data = data.model_dump(exclude_unset=True)`（第 197 行）之后插入：

```python
    if "assignee_id" in update_data:
        await _validate_agent_assignee(db, sprint.project_id, update_data["assignee_id"])
```

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && uv run --extra dev pytest tests/test_sprint_agent_assignee.py tests/test_sprints_api.py tests/test_sprints_extra.py -v`
Expected: 全部 passed

- [ ] **Step 5: 提交**

```bash
cd backend && git add app/sprints/router.py tests/test_sprint_agent_assignee.py && git commit -m "feat: allow assigning sprint items to project-member agents"
```

---

### Task 6: Owner 仅人类守卫

**Files:**
- Create: `backend/tests/test_owner_human_only.py`
- Modify: `backend/app/work_items/router.py`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_owner_human_only.py`：

```python
"""Work item ownership is a governance role: humans only."""
import uuid

import httpx
import pytest

from app.models.user import User, UserKind


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


def _agent_row() -> User:
    return User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@agents.rdtools.local",
        user_kind=UserKind.agent.value,
        agent_name="claude-code",
    )


@pytest.mark.asyncio
async def test_create_with_agent_owner_rejected(db_session, app_client, seed_project):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/work-items/",
            json={
                "title": "Owned by agent",
                "project_id": str(seed_project.id),
                "owner_id": str(agent.id),
            },
        )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_create_with_human_owner_ok(db_session, app_client, seed_project, seed_user):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/work-items/",
            json={
                "title": "Owned by human",
                "project_id": str(seed_project.id),
                "owner_id": str(seed_user.id),
            },
        )
    assert r.status_code == 201
    assert r.json()["owner_id"] == str(seed_user.id)


@pytest.mark.asyncio
async def test_update_owner_to_agent_rejected(db_session, app_client, seed_project, seed_user):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/work-items/",
            json={"title": "T", "project_id": str(seed_project.id)},
        )
        item_id = r.json()["id"]
        r2 = await c.put(
            f"/api/v1/work-items/{item_id}", json={"owner_id": str(agent.id)}
        )
    assert r2.status_code == 400
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run --extra dev pytest tests/test_owner_human_only.py -v`
Expected: 第 1、3 个 FAIL（返回 201）、第 2 个 PASS

- [ ] **Step 3: 实现**

`backend/app/work_items/router.py`：import 区加入 `from app.models.user import User, UserKind`（`User` 已有则只补 `UserKind`）。在 `create_work_item`（第 90 行）之前插入：

```python
async def _ensure_human_owner(db: AsyncSession, owner_id: uuid.UUID | None) -> None:
    """Governance rule: owners are humans; agents may only execute."""
    if owner_id is None:
        return
    owner = await db.get(User, owner_id)
    if owner is not None and owner.user_kind == UserKind.agent.value:
        raise HTTPException(status_code=400, detail="事项责任人必须是人类成员")
```

`create_work_item` 中，在 `work_item = WorkItem(**data.model_dump(), reporter_id=current_user.id)`（第 101 行）之前插入：

```python
    await _ensure_human_owner(db, data.owner_id)
```

`update_work_item` 中，在 `update_data = data.model_dump(exclude_unset=True)`（第 206 行）之后插入：

```python
    if "owner_id" in update_data:
        await _ensure_human_owner(db, update_data["owner_id"])
```

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && uv run --extra dev pytest tests/test_owner_human_only.py tests/test_work_items_api.py -v`
Expected: 全部 passed

- [ ] **Step 5: 提交**

```bash
cd backend && git add app/work_items/router.py tests/test_owner_human_only.py && git commit -m "feat: restrict work item ownership to human members"
```

---

### Task 7: run↔工作项挂接（启动透传 + 查询端点）

**Files:**
- Modify: `backend/app/code_agent/service.py:102-142`
- Modify: `backend/app/projects/service.py:467-500`
- Modify: `backend/app/projects/router.py:282-288`（docstring）
- Modify: `backend/app/code_agent/schemas.py:30-50`
- Modify: `backend/app/work_items/router.py`（新增端点）
- Create: `backend/tests/test_run_work_item_link.py`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_run_work_item_link.py`：

```python
"""Coding agent runs must link to work items within the same project."""
import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.coding_agent_run import CodingAgentRun
from app.models.project import Project
from app.models.repository import Repository
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_start_run_rejects_unknown_work_item(db_session, app_client, seed_project):
    repo = Repository(
        project_id=seed_project.id,
        name="r",
        url="https://example.test/r.git",
    )
    db_session.add(repo)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/projects/{seed_project.id}/coding-agent-runs",
            json={"prompt": "p", "work_item_id": str(uuid.uuid4())},
        )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_start_run_rejects_cross_project_work_item(
    db_session, app_client, seed_project, seed_user
):
    other = Project(
        name="Other", key=f"P{uuid.uuid4().hex[:6].upper()}", owner_id=seed_user.id
    )
    db_session.add(other)
    await db_session.flush()
    db_session.add(
        Repository(project_id=seed_project.id, name="r", url="https://example.test/r.git")
    )
    foreign_item = WorkItem(title="Foreign", project_id=other.id)
    db_session.add(foreign_item)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/projects/{seed_project.id}/coding-agent-runs",
            json={"prompt": "p", "work_item_id": str(foreign_item.id)},
        )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_list_runs_by_work_item(db_session, app_client, seed_project, seed_user):
    work_item = WorkItem(title="Linked", project_id=seed_project.id)
    db_session.add(work_item)
    await db_session.flush()
    db_session.add(
        CodingAgentRun(
            project_id=seed_project.id,
            user_id=seed_user.id,
            agent_name="claude-code",
            prompt="p",
            workspace_path="/tmp/ws",
            work_item_id=work_item.id,
        )
    )
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/work-items/{work_item.id}/coding-agent-runs")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1
    assert body[0]["work_item_id"] == str(work_item.id)
    assert body[0]["agent_name"] == "claude-code"


@pytest.mark.asyncio
async def test_list_runs_unknown_work_item_404(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/work-items/{uuid.uuid4()}/coding-agent-runs")
    assert r.status_code == 404
```

说明：happy-path 启动会派生后台 ACP 任务，不在 API 层断言；持久化已由 Task 2 的模型测试覆盖，本任务断言校验分支与查询端点。

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run --extra dev pytest tests/test_run_work_item_link.py -v`
Expected: 第 1、2 个 FAIL（当前忽略未知键，返回 201）；第 3 个 FAIL（端点不存在）；第 4 个 PASS（Starlette 无路由默认 404，实现后语义仍为业务 404"事项不存在"）

- [ ] **Step 3: 实现**

`backend/app/code_agent/service.py`：`start_run` 签名（第 102-110 行）在 `timeout_seconds` 之后加一个参数：

```python
        work_item_id: uuid.UUID | None = None,
```

在 `CodingAgentRun(...)` 构造（第 124-134 行）的 `timeout_seconds=timeout,` 之后加一行：

```python
            work_item_id=work_item_id,
```

`backend/app/projects/service.py`：`start_project_code_agent_run` 中，在 prompt 校验（第 485-486 行）之后插入：

```python
    work_item_id = body.get("work_item_id")
    if work_item_id is not None:
        if not isinstance(work_item_id, uuid.UUID):
            try:
                work_item_id = uuid.UUID(str(work_item_id))
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="work_item_id 必须是 UUID") from exc
        linked_item = await db.get(WorkItem, work_item_id)
        if linked_item is None or linked_item.project_id != project_id:
            raise HTTPException(status_code=400, detail="工作项不存在或不属于该项目")
```

并在 `service.start_run(...)` 调用（第 489-496 行）的 `timeout_seconds=body.get("timeout_seconds"),` 之后加：

```python
            work_item_id=work_item_id,
```

（`WorkItem` 已在第 29 行 import。）

`backend/app/projects/router.py`：`start_project_code_agent_run` 的 docstring（第 284-285 行）改为：

```python
    请求体: ``{"prompt": "...", "agent_name": "claude-code"(可选),
              "timeout_seconds": 1800(可选), "work_item_id": "<uuid>"(可选)}``
```

`backend/app/code_agent/schemas.py`：`CodingAgentRunResponse` 的 `project_id`（第 33 行）之后加：

```python
    work_item_id: uuid.UUID | None = None
```

`backend/app/work_items/router.py`：import 区加入 `from app.models.coding_agent_run import CodingAgentRun`。在 `update_work_item` 结束（第 231 行 `return work_item`）之后、`@router.patch("/{work_item_id}/status"...`（第 234 行）之前插入：

```python
@router.get("/{work_item_id}/coding-agent-runs", response_model=list[dict])
async def list_work_item_code_agent_runs(
    work_item_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """工作项关联的 coding agent 运行（交付证据链）。"""
    result = await db.execute(select(WorkItem).where(WorkItem.id == work_item_id))
    work_item = result.scalar_one_or_none()
    if not work_item:
        raise HTTPException(status_code=404, detail="事项不存在")
    if work_item.project_id:
        await ensure_project_permission(
            db, current_user, work_item.project_id,
            PermissionResource.work_items, PermissionAction.view,
        )
    runs = await db.execute(
        select(CodingAgentRun)
        .where(CodingAgentRun.work_item_id == work_item_id)
        .order_by(CodingAgentRun.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "id": str(r.id), "agent_name": r.agent_name, "status": r.status,
            "work_item_id": str(r.work_item_id) if r.work_item_id else None,
            "summary": r.summary,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        }
        for r in runs.scalars().all()
    ]
```

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && uv run --extra dev pytest tests/test_run_work_item_link.py tests/test_code_agent.py tests/test_code_agent_router_extra.py -v`
Expected: 全部 passed

- [ ] **Step 5: 提交**

```bash
cd backend && git add app/code_agent/service.py app/projects/service.py app/projects/router.py app/code_agent/schemas.py app/work_items/router.py tests/test_run_work_item_link.py && git commit -m "feat: link coding agent runs to work items with same-project validation"
```

---

### Task 8: actor 标注落笔（move_card + AuditService）

**Files:**
- Create: `backend/tests/test_actor_annotation.py`
- Modify: `backend/app/lean_kanban/service.py:265-271`
- Modify: `backend/app/audit_logs/service.py:22-50`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_actor_annotation.py`：

```python
"""Governance events must record executor type."""
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.lean_kanban import service as kanban_service
from app.models.lean_kanban import KanbanBoard, KanbanCardMove
from app.models.user import User, UserKind
from app.models.work_item import WorkItem


@pytest.mark.asyncio
async def test_move_card_records_agent_actor(db_session: AsyncSession, seed_project):
    agent = User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@agents.rdtools.local",
        user_kind=UserKind.agent.value,
        agent_name="claude-code",
    )
    db_session.add(agent)
    board = KanbanBoard(project_id=seed_project.id, name="b")
    work_item = WorkItem(title="Card", project_id=seed_project.id)
    db_session.add_all([board, work_item])
    await db_session.flush()

    await kanban_service.move_card(db_session, agent, board.id, work_item.id, "done")

    move = (
        (await db_session.execute(select(KanbanCardMove))).scalars().one()
    )
    assert move.actor_type == "agent"
    assert str(move.moved_by_id) == str(agent.id)


@pytest.mark.asyncio
async def test_audit_action_accepts_actor_type(db_session: AsyncSession):
    entry = await AuditService.log_action(
        db_session,
        user_id=None,
        action="probe.system",
        entity_type="sprint",
        actor_type="system",
    )
    assert entry.actor_type == "system"


@pytest.mark.asyncio
async def test_audit_action_defaults_to_human(db_session: AsyncSession):
    entry = await AuditService.log_action(
        db_session, user_id=None, action="probe.default", entity_type="sprint"
    )
    assert entry.actor_type == "human"
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run --extra dev pytest tests/test_actor_annotation.py -v`
Expected: 第 1 个 FAIL（`actor_type` 恒为 default 'human'）、第 2 个 FAIL（`log_action` 无 `actor_type` 参数）、第 3 个 PASS

- [ ] **Step 3: 实现**

`backend/app/lean_kanban/service.py`：`move_card` 中 `db.add(KanbanCardMove(...))`（第 265-271 行）的 `moved_by_id=user.id,` 之后加：

```python
        actor_type=user.actor_type,
```

`backend/app/audit_logs/service.py`：import 区加入 `from app.core.actor import ActorType`；`log_action` 签名（第 22-31 行）在 `request: Request | None = None,` 之后加：

```python
        actor_type: str | None = None,
```

`entry = AuditLog(...)` 构造（第 42-50 行）的 `user_agent=user_agent,` 之后加：

```python
            actor_type=actor_type or ActorType.human.value,
```

docstring 补一句：``actor_type`` defaults to ``human``; automation contexts pass ``system`` explicitly.``

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && uv run --extra dev pytest tests/test_actor_annotation.py tests/test_lean_kanban_service.py tests/test_lean_kanban_extra.py tests/test_audit_logs_api.py tests/test_audit_logs_extra.py -v`
Expected: 全部 passed

- [ ] **Step 5: 提交**

```bash
cd backend && git add app/lean_kanban/service.py app/audit_logs/service.py tests/test_actor_annotation.py && git commit -m "feat: record actor_type on card moves and audit entries"
```

---

### Task 9: AI 采纳台账服务

**Files:**
- Create: `backend/app/ai/decisions.py`
- Create: `backend/tests/test_ai_decision_ledger.py`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_ai_decision_ledger.py`：

```python
"""AI decision ledger service: write, query, aggregate, transactional."""
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.decisions import decision_summary, list_decisions, record_decision
from app.models.ai_decision import AIDecisionEvent


@pytest.mark.asyncio
async def test_record_and_list_decisions(db_session: AsyncSession, seed_user):
    subject = uuid.uuid4()
    await record_decision(
        db_session,
        subject_type="schedule_suggestion",
        subject_id=subject,
        decision="accepted",
        user_id=seed_user.id,
    )
    await record_decision(
        db_session,
        subject_type="test_case_draft",
        subject_id=uuid.uuid4(),
        decision="rejected",
        user_id=seed_user.id,
    )

    events = await list_decisions(db_session)
    assert len(events) == 2

    only_schedule = await list_decisions(db_session, subject_type="schedule_suggestion")
    assert len(only_schedule) == 1
    assert only_schedule[0].decision == "accepted"
    assert str(only_schedule[0].subject_id) == str(subject)

    by_subject = await list_decisions(db_session, subject_id=subject)
    assert len(by_subject) == 1


@pytest.mark.asyncio
async def test_record_decision_rejects_unknown_value(db_session: AsyncSession):
    with pytest.raises(ValueError):
        await record_decision(
            db_session,
            subject_type="schedule_suggestion",
            subject_id=uuid.uuid4(),
            decision="maybe",
        )


@pytest.mark.asyncio
async def test_decision_summary_counts(db_session: AsyncSession):
    for decision in ("accepted", "accepted", "rejected", "modified"):
        await record_decision(
            db_session,
            subject_type="schedule_suggestion",
            subject_id=uuid.uuid4(),
            decision=decision,
        )
    summary = await decision_summary(db_session, subject_type="schedule_suggestion")
    assert summary == {"accepted": 2, "rejected": 1, "modified": 1}


@pytest.mark.asyncio
async def test_ledger_is_transactional_with_caller(db_session: AsyncSession):
    await record_decision(
        db_session,
        subject_type="schedule_suggestion",
        subject_id=uuid.uuid4(),
        decision="accepted",
    )
    await db_session.rollback()

    remaining = (await db_session.execute(select(AIDecisionEvent))).scalars().all()
    assert remaining == []
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run --extra dev pytest tests/test_ai_decision_ledger.py -v`
Expected: FAIL（`ModuleNotFoundError: app.ai.decisions`）

- [ ] **Step 3: 实现服务**

创建 `backend/app/ai/decisions.py`：

```python
"""AI decision ledger — append-only record of human decisions on AI outputs.

Retro/prompt-optimization data source: adoption rate and decision latency
per AI output type. Write paths share the caller's transaction so the
ledger can never diverge from the business change it certifies.
"""
from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_decision import AIDecisionEvent, AIDecisionType


async def record_decision(
    db: AsyncSession,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    decision: str,
    user_id: uuid.UUID | None = None,
    note: str | None = None,
) -> AIDecisionEvent:
    """Append one decision; flushes so the caller's commit makes it atomic."""
    if decision not in {item.value for item in AIDecisionType}:
        raise ValueError(f"未知的 AI 决策类型: {decision}")
    event = AIDecisionEvent(
        subject_type=subject_type,
        subject_id=subject_id,
        decision=decision,
        user_id=user_id,
        note=note,
    )
    db.add(event)
    await db.flush()
    return event


async def list_decisions(
    db: AsyncSession,
    *,
    subject_type: str | None = None,
    subject_id: uuid.UUID | None = None,
    limit: int = 100,
) -> list[AIDecisionEvent]:
    stmt = (
        select(AIDecisionEvent)
        .order_by(AIDecisionEvent.decided_at.desc())
        .limit(limit)
    )
    if subject_type is not None:
        stmt = stmt.where(AIDecisionEvent.subject_type == subject_type)
    if subject_id is not None:
        stmt = stmt.where(AIDecisionEvent.subject_id == subject_id)
    return list((await db.execute(stmt)).scalars().all())


async def decision_summary(
    db: AsyncSession,
    *,
    subject_type: str | None = None,
) -> dict:
    """Adoption metrics per decision value, e.g. {"accepted": 7, "rejected": 2}."""
    stmt = select(
        AIDecisionEvent.decision, func.count(AIDecisionEvent.id)
    ).group_by(AIDecisionEvent.decision)
    if subject_type is not None:
        stmt = stmt.where(AIDecisionEvent.subject_type == subject_type)
    return {decision: count for decision, count in (await db.execute(stmt)).all()}
```

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && uv run --extra dev pytest tests/test_ai_decision_ledger.py tests/test_ai_schedule_model.py -v`
Expected: 全部 passed

- [ ] **Step 5: 提交**

```bash
cd backend && git add app/ai/decisions.py tests/test_ai_decision_ledger.py && git commit -m "feat: add AI decision ledger service"
```

---

### Task 10: 成员出口 + 全量验证 + 文档

**Files:**
- Modify: `backend/app/projects/service.py:391`（概览成员数）
- Modify: `backend/app/projects/service.py:28`（import）
- Modify: `backend/app/teams/schemas.py:70-79`
- Modify: `backend/app/teams/router.py:31-40`
- Modify: `docs/superpowers/specs/2026-09-02-actor-foundation-design.md`（如执行中再发现偏差）
- Modify: `README.md`（如有新验证命令；无则跳过）

- [ ] **Step 1: 概览成员数仅计人类（先写失败测试）**


在 `backend/tests/test_actor_models.py` 顶部 import 区加入 `import httpx`（与既有 import 合并）；文件末尾追加：
```python
@pytest.mark.asyncio
async def test_project_overview_counts_only_human_members(
    db_session, app_client, seed_project, seed_user
):
    from app.models.team import ProjectMember

    agent = User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@agents.rdtools.local",
        user_kind=UserKind.agent.value,
        agent_name="claude-code",
    )
    db_session.add(agent)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=seed_project.id, user_id=agent.id))
    await db_session.flush()

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        r = await c.get(f"/api/v1/projects/{seed_project.id}/overview")
    assert r.status_code == 200
    assert r.json()["member_count"] == 1  # 只算 seed_user，agent 不计
```

Run: `cd backend && uv run --extra dev pytest tests/test_actor_models.py::test_project_overview_counts_only_human_members -v`
Expected: FAIL（当前 `member_count == 2`）

- [ ] **Step 2: 实现概览计数过滤**

`backend/app/projects/service.py` 第 28 行 import 改为：

```python
from app.models.user import User, UserKind, UserRole
```

第 391 行：

```python
    member_count = await _count(db, ProjectMember, ProjectMember.project_id == project_id)
```

改为：

```python
    member_count = await db.scalar(
        select(func.count(ProjectMember.id))
        .select_from(ProjectMember)
        .join(User, User.id == ProjectMember.user_id)
        .where(
            ProjectMember.project_id == project_id,
            User.user_kind == UserKind.human.value,
        )
    )
```

Run: `cd backend && uv run --extra dev pytest tests/test_actor_models.py -v`
Expected: 全部 passed

- [ ] **Step 3: MemberResponse 暴露 user_kind**

`backend/app/teams/schemas.py` 的 `MemberResponse`（第 70-79 行）在 `full_name` 之后加：

```python
    user_kind: str = "human"
```

`backend/app/teams/router.py` 的 `_to_member_response`（第 31-40 行）在 `full_name=...` 之后加：

```python
        user_kind=member.user.user_kind if member.user else "human",
```

Run: `cd backend && uv run --extra dev pytest tests/test_teams_api.py tests/test_actor_models.py -v`
Expected: 全部 passed（若 `tests/test_teams_api.py` 不存在，运行 `uv run --extra dev pytest tests/ -k "team" -v` 覆盖相关用例）

- [ ] **Step 4: 全量验证（README 命令链）**

```bash
cd backend
uv run --extra dev pytest
uv run --extra dev pytest \
  --cov=app.work_items.status --cov=app.work_items.intake \
  --cov=app.work_items.operations --cov=app.work_items.queries \
  --cov-branch --cov-fail-under=90 \
  tests/test_work_item_status_use_case.py tests/test_work_items_api.py \
  tests/test_work_item_intake.py tests/test_work_item_queries.py
uv run python -m compileall app
uv run pyright app scripts
uv run ruff check app scripts
db_dir="$(mktemp -d)"
RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$db_dir/rdtools.db" uv run alembic upgrade head
RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$db_dir/rdtools.db" uv run alembic check
```

Expected: 全部通过；p95/语句数基准不涉及本变更（未触碰 status 流转热路径）。

- [ ] **Step 5: 提交**

```bash
git add backend/app/projects/service.py backend/app/teams/schemas.py backend/app/teams/router.py backend/tests/test_actor_models.py docs/superpowers/specs/2026-09-02-actor-foundation-design.md
git commit -m "feat: human-only overview member count and member user_kind exposure"
```

---

## 完成定义（对照 spec 验收）

| spec 条目 | 任务 |
|---|---|
| D1 agent 即用户行 | Task 1 |
| D2 责任人/执行者分离 | Task 5 + Task 6 |
| D3 认证边界 | Task 4 |
| D4 actor_type 推导 | Task 1（属性）+ Task 8（落笔） |
| D5 采纳台账 | Task 2（模型）+ Task 9（服务） |
| §4 迁移 | Task 3 |
| §5 run 挂接 | Task 7 |
| §5 成员出口盘点落地 | Task 10 |
| §7 测试策略 | 各任务 TDD + Task 10 全量链 |

**明示不在本计划内**（spec §8）：容量/WIP/指标页、自动路由、仪式自动化、`AgentRun`（AI 助手型）挂接、前端界面。
