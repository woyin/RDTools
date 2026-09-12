"""Tests for Work Items MCP tools."""

import json
import uuid
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from mcp_server.session import set_current_user


@pytest.fixture(autouse=True)
def _patch_db_session(db_session, monkeypatch):
    """将所有 tool 内部的 get_db_session 替换为测试内存数据库 session。"""

    @asynccontextmanager
    async def _fake_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    import mcp_server.tools.work_items as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_work_items(db_session, seed_user, seed_project):
    """list_work_items 在空库时应返回空列表。"""
    from mcp_server.tools.work_items import list_work_items

    set_current_user(seed_user)
    result = await list_work_items(project_id=str(seed_project.id))
    assert '"items": []' in result or '"items":[]' in result


@pytest.mark.asyncio
async def test_create_work_item(db_session, seed_user, seed_project):
    """create_work_item 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.work_items import create_work_item

    set_current_user(seed_user)
    result = await create_work_item(
        title="测试工作项",
        project_id=str(seed_project.id),
        item_type="task",
        priority="high",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_work_item(db_session, seed_user, seed_project):
    """get_work_item 应能返回已创建的工作项。"""
    from mcp_server.tools.work_items import create_work_item, get_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="待查询工作项",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    item_id = data["id"]

    result = await get_work_item(item_id)
    assert "待查询工作项" in result


@pytest.mark.asyncio
async def test_update_work_item(db_session, seed_user, seed_project):
    """update_work_item 应返回包含 '已更新' 的确认信息。"""
    from mcp_server.tools.work_items import create_work_item, update_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="待更新工作项",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    item_id = data["id"]

    result = await update_work_item(
        item_id=item_id,
        title="更新后标题",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_work_item(db_session, seed_user, seed_project):
    """delete_work_item 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.work_items import create_work_item, delete_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="待删除工作项",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    item_id = data["id"]

    result = await delete_work_item(item_id=item_id)
    assert "已删除" in result


@pytest.mark.asyncio
async def test_transition_work_item(db_session, seed_user, seed_project):
    """transition_work_item 在合法流转时应成功。"""
    from mcp_server.tools.work_items import (
        create_work_item,
        transition_work_item,
    )

    set_current_user(seed_user)
    created = await create_work_item(
        title="待流转工作项",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    item_id = data["id"]

    # needs_triage -> ready_for_planning (合法)
    result = await transition_work_item(
        item_id=item_id,
        new_status="ready_for_planning",
    )
    assert "已流转" in result


@pytest.mark.asyncio
async def test_transition_work_item_invalid(db_session, seed_user, seed_project):
    """transition_work_item 在非法流转时应返回错误。"""
    from mcp_server.tools.work_items import (
        create_work_item,
        transition_work_item,
    )

    set_current_user(seed_user)
    created = await create_work_item(
        title="非法流转工作项",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    item_id = data["id"]

    # needs_triage -> done (非法)
    result = await transition_work_item(
        item_id=item_id,
        new_status="done",
    )
    assert "错误" in result


@pytest.mark.asyncio
async def test_get_work_item_not_found(db_session, seed_user, seed_project):
    """get_work_item 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.work_items import get_work_item
    import uuid as _uuid

    set_current_user(seed_user)
    result = await get_work_item(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result or "不存在" in result


@pytest.mark.asyncio
async def test_create_work_item_with_optional_fields(db_session, seed_user, seed_project):
    """create_work_item 带 description/owner_id/parent_id 应成功。"""
    from mcp_server.tools.work_items import create_work_item

    set_current_user(seed_user)
    # 先创建父工作项
    parent = await create_work_item(
        title="父工作项",
        project_id=str(seed_project.id),
    )
    parent_data = json.loads(parent.strip().split("\n")[1])
    parent_id = parent_data["id"]

    result = await create_work_item(
        title="带选项的工作项",
        project_id=str(seed_project.id),
        item_type="task",
        priority="high",
        description="这是一个详细描述",
        owner_id=str(seed_user.id),
        parent_id=parent_id,
    )
    assert "已创建" in result
    data = json.loads(result.strip().split("\n")[1])
    assert data["description"] == "这是一个详细描述"


@pytest.mark.asyncio
async def test_update_work_item_optional_fields(db_session, seed_user, seed_project):
    """update_work_item 应能更新 description/status/priority/owner_id。"""
    from mcp_server.tools.work_items import create_work_item, update_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="待更新全部字段",
        project_id=str(seed_project.id),
    )
    item_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await update_work_item(
        item_id=item_id,
        description="新描述",
        status="ready_for_planning",
        priority="critical",
        owner_id=str(seed_user.id),
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_transition_work_item_not_found(db_session, seed_user, seed_project):
    """transition_work_item 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.work_items import transition_work_item

    set_current_user(seed_user)
    import uuid as _uuid

    result = await transition_work_item(
        item_id=str(_uuid.uuid4()),
        new_status="ready_for_planning",
    )
    assert "错误" in result
    assert "不存在" in result


@pytest.mark.asyncio
async def test_assign_work_item(db_session, seed_user, seed_project):
    """assign_work_item 应能成功分配负责人。"""
    from mcp_server.tools.work_items import create_work_item, assign_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="待分配工作项",
        project_id=str(seed_project.id),
    )
    item_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await assign_work_item(
        item_id=item_id,
        owner_id=str(seed_user.id),
    )
    assert "已指派" in result


@pytest.mark.asyncio
async def test_bulk_update_work_items(db_session, seed_user, seed_project):
    """A12: status 混用其它字段被拒绝；纯字段与纯状态分别可用。"""
    from mcp_server.tools.work_items import create_work_item, bulk_update_work_items

    set_current_user(seed_user)
    created1 = await create_work_item(
        title="批量更新项1",
        project_id=str(seed_project.id),
    )
    id1 = json.loads(created1.strip().split("\n")[1])["id"]

    created2 = await create_work_item(
        title="批量更新项2",
        project_id=str(seed_project.id),
    )
    id2 = json.loads(created2.strip().split("\n")[1])["id"]

    mixed = await bulk_update_work_items(
        item_ids=[id1, id2],
        status="ready_for_planning",
        priority="high",
    )
    assert "错误" in mixed
    assert "混用" in mixed

    atomic = await bulk_update_work_items(
        item_ids=[id1, id2],
        status="ready_for_planning",
    )
    data = json.loads(atomic)
    assert len(data["updated"]) == 2
    assert all(item["status"] == "ready_for_planning" for item in data["updated"])


@pytest.mark.asyncio
async def test_bulk_update_work_items_partial_error(db_session, seed_user, seed_project):
    """A12: status 批量是全有或全无——一个不存在则整体不修改。"""
    from mcp_server.tools.work_items import create_work_item, bulk_update_work_items
    import uuid as _uuid

    set_current_user(seed_user)
    created = await create_work_item(
        title="批量更新有效项",
        project_id=str(seed_project.id),
    )
    valid_id = json.loads(created.strip().split("\n")[1])["id"]
    fake_id = str(_uuid.uuid4())

    result = await bulk_update_work_items(
        item_ids=[valid_id, fake_id],
        status="in_progress",
    )
    data = json.loads(result)
    assert data["updated"] == []
    assert len(data["errors"]) == 1
    assert fake_id in data["errors"][0]["id"]

    from app.models.work_item import WorkItem

    item = await db_session.get(WorkItem, uuid.UUID(valid_id))
    assert item.status == "needs_triage"  # untouched


@pytest.mark.asyncio
async def test_bulk_update_work_items_no_fields(db_session, seed_user, seed_project):
    """bulk_update_work_items 不提供更新字段时应返回错误。"""
    from mcp_server.tools.work_items import create_work_item, bulk_update_work_items

    set_current_user(seed_user)
    created = await create_work_item(
        title="批量更新无字段",
        project_id=str(seed_project.id),
    )
    item_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await bulk_update_work_items(item_ids=[item_id])
    assert "错误" in result
    assert "至少需要提供一个要更新的字段" in result


# --- A10: shared visibility for MCP reads -------------------------------------


async def _seed_foreign_item(db_session, seed_user):
    """An item in a project the caller cannot see; returns its id."""
    from app.models.project import Project
    from app.models.user import User
    from app.models.work_item import WorkItem
    import uuid as _uuid

    stranger = User(
        username=f"mcp-stranger-{_uuid.uuid4().hex[:6]}",
        email=f"{_uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    project = Project(
        name=f"MCP-{_uuid.uuid4().hex[:6]}",
        key=f"M{_uuid.uuid4().hex[:6].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(project)
    await db_session.flush()
    item = WorkItem(title="Hidden item", project_id=project.id, reporter_id=stranger.id)
    db_session.add(item)
    await db_session.flush()
    return str(item.id)


@pytest.mark.asyncio
async def test_list_excludes_invisible_projects_from_items_and_total(
    db_session, seed_user, seed_project
):
    from mcp_server.tools.work_items import list_work_items

    set_current_user(seed_user)
    foreign_id = await _seed_foreign_item(db_session, seed_user)

    result = await list_work_items()
    data = json.loads(result)
    assert all(item["id"] != foreign_id for item in data["items"])
    assert data["total"] == sum(
        1 for item in data["items"] if item["id"] != foreign_id
    )


@pytest.mark.asyncio
async def test_get_by_id_cannot_bypass_visibility(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import get_work_item

    set_current_user(seed_user)
    foreign_id = await _seed_foreign_item(db_session, seed_user)
    result = await get_work_item(foreign_id)
    assert "错误" in result


@pytest.mark.asyncio
async def test_scoped_identity_list_respects_scope(db_session, seed_user, seed_project):
    """A scope-restricted MCP identity never sees outside-scope items."""
    from app.core.execution_context import ExecutionContext
    from app.core.execution_context import set_execution_context
    from mcp_server.tools.work_items import list_work_items

    set_current_user(seed_user)
    foreign_id = await _seed_foreign_item(db_session, seed_user)
    token = set_execution_context(
        ExecutionContext.from_authentication(
            seed_user,
            entrypoint="mcp",
            scopes={"projects": [str(seed_project.id)], "entities": []},
        )
    )
    try:
        result = await list_work_items()
    finally:
        from app.core.execution_context import reset_execution_context
        reset_execution_context(token)
    data = json.loads(result)
    assert all(item["id"] != foreign_id for item in data["items"])
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_page_size_is_capped(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import list_work_items

    set_current_user(seed_user)
    result = await list_work_items(page=1, page_size=100000)
    assert "错误" not in result
    data = json.loads(result)
    assert data["page_size"] <= 200


@pytest.mark.asyncio
async def test_sprint_filter_is_rejected_not_ignored(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import list_work_items

    set_current_user(seed_user)
    result = await list_work_items(sprint_id="some-sprint")
    assert "错误" in result
    assert "sprint_id" in result


# --- A11: MCP writes flow through the governed use cases ----------------------


@pytest.mark.asyncio
async def test_mcp_create_records_mcp_entrypoint_audit(db_session, seed_user, seed_project):
    """Web and MCP produce the same business result with entrypoint attribution."""
    from sqlalchemy import select

    from app.models.audit_log import AuditLog
    from mcp_server.tools.work_items import create_work_item

    set_current_user(seed_user)
    result = await create_work_item(
        title="MCP audited item",
        project_id=str(seed_project.id),
    )
    item_id = json.loads(result.strip().split("\n")[1])["id"]

    entry = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "work_item.create",
                AuditLog.entity_id == item_id,
            )
        )
    ).scalar_one()
    assert json.loads(entry.changes)["entrypoint"] == "mcp"
    # Same business result as Web: reporter = caller, revision starts at 1.
    from app.models.work_item import WorkItem

    item = await db_session.get(WorkItem, uuid.UUID(item_id))
    assert item.reporter_id == seed_user.id
    assert item.revision == 1


@pytest.mark.asyncio
async def test_mcp_create_rejects_agent_owner(db_session, seed_user, seed_project):
    from app.models.user import User, UserKind
    from mcp_server.tools.work_items import create_work_item

    agent = User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        user_kind=UserKind.agent.value,
    )
    db_session.add(agent)
    await db_session.flush()

    set_current_user(seed_user)
    result = await create_work_item(
        title="bad owner",
        project_id=str(seed_project.id),
        owner_id=str(agent.id),
    )
    assert "错误" in result
    assert "人类成员" in result


@pytest.mark.asyncio
async def test_mcp_invalid_transition_rejected(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import create_work_item, transition_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="terminal", project_id=str(seed_project.id), item_type="task"
    )
    item_id = json.loads(created.strip().split("\n")[1])["id"]

    # Move to the closed terminal state first; closed has no outgoing moves.
    first = await transition_work_item(item_id=item_id, new_status="closed")
    assert "已流转" in first
    result = await transition_work_item(item_id=item_id, new_status="in_progress")
    assert "错误" in result
    # Workflow state unchanged.
    from app.models.work_item import WorkItem

    item = await db_session.get(WorkItem, uuid.UUID(item_id))
    assert item.status == "closed"


@pytest.mark.asyncio
async def test_mcp_stale_revision_reports_conflict(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import create_work_item, update_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="conflict target", project_id=str(seed_project.id)
    )
    item_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await update_work_item(
        item_id=item_id,
        description="late writer",
        expected_revision=999,
    )
    assert "revision_conflict" in result
    from app.models.work_item import WorkItem

    item = await db_session.get(WorkItem, uuid.UUID(item_id))
    assert item.description is None


@pytest.mark.asyncio
async def test_mcp_write_persists_after_request(db_session, seed_user, seed_project):
    """The MCP session commits at request end (A03): the write survives."""
    from sqlalchemy import select

    from app.models.work_item import WorkItem
    from mcp_server.tools.work_items import create_work_item

    set_current_user(seed_user)
    await create_work_item(
        title="persisted via MCP",
        project_id=str(seed_project.id),
    )

    rows = (
        await db_session.execute(
            select(WorkItem).where(WorkItem.title == "persisted via MCP")
        )
    ).scalars().all()
    assert len(rows) == 1


# --- A12: dedicated atomic bulk transition tool -------------------------------


@pytest.mark.asyncio
async def test_bulk_transition_all_or_nothing(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import create_work_item, bulk_transition_work_items
    import uuid as _uuid

    set_current_user(seed_user)
    ids = []
    for index in range(3):
        created = await create_work_item(
            title=f"atomic {index}", project_id=str(seed_project.id)
        )
        ids.append(json.loads(created.strip().split("\n")[1])["id"])

    # One invalid target (closed is terminal) blocks every change.
    await bulk_transition_work_items(item_ids=[ids[0]], new_status="closed")
    result = await bulk_transition_work_items(
        item_ids=[*ids, str(_uuid.uuid4())], new_status="in_progress"
    )
    data = json.loads(result)
    assert data["updated"] == []
    assert len(data["errors"]) >= 1

    from app.models.work_item import WorkItem

    for raw_id in ids:
        item = await db_session.get(WorkItem, uuid.UUID(raw_id))
        assert item.status != "in_progress"

    # ids[0] is closed (terminal); the remaining two move together.
    ok = await bulk_transition_work_items(
        item_ids=ids[1:], new_status="ready_for_planning"
    )
    data = json.loads(ok)
    assert len(data["updated"]) == 2
    assert all(item["status"] == "ready_for_planning" for item in data["updated"])


@pytest.mark.asyncio
async def test_bulk_transition_supports_expected_revisions(db_session, seed_user, seed_project):
    from mcp_server.tools.work_items import create_work_item, bulk_transition_work_items

    set_current_user(seed_user)
    created = await create_work_item(title="rev guard", project_id=str(seed_project.id))
    item_id = json.loads(created.strip().split("\n")[1])["id"]

    stale = await bulk_transition_work_items(
        item_ids=[item_id],
        new_status="needs_review",
        expected_revisions={item_id: 999},
    )
    data = json.loads(stale)
    assert data["updated"] == []
    assert data["errors"][0]["code"] == "revision_conflict"

    good = await bulk_transition_work_items(
        item_ids=[item_id],
        new_status="needs_review",
        expected_revisions={item_id: 1},
    )
    data = json.loads(good)
    assert len(data["updated"]) == 1


@pytest.mark.asyncio
async def test_bulk_transition_permission_failure_does_not_leak_ids(
    db_session, app_client, seed_user
):
    """A forbidden batch reports the denial without echoing target IDs."""
    from httpx import ASGITransport, AsyncClient

    from app.main import app
    from mcp_server.session import get_db_session as _real_get_db_session  # noqa: F401

    foreign_user = None
    from app.models.project import Project
    from app.models.user import User
    from app.models.work_item import WorkItem
    import uuid as _uuid

    stranger = User(
        username=f"noleak-{_uuid.uuid4().hex[:6]}",
        email=f"{_uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    project = Project(
        name=f"Noleak-{_uuid.uuid4().hex[:6]}",
        key=f"N{_uuid.uuid4().hex[:6].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(project)
    await db_session.flush()
    item = WorkItem(title="secret", project_id=project.id, reporter_id=stranger.id)
    db_session.add(item)
    await db_session.flush()
    foreign_user = stranger

    set_current_user(seed_user)  # not a member of the foreign project
    from mcp_server.tools.work_items import bulk_transition_work_items

    result = await bulk_transition_work_items(
        item_ids=[str(item.id)], new_status="needs_review"
    )
    assert "错误" in result
    assert str(item.id) not in result  # no ID leakage
    assert foreign_user is not None
