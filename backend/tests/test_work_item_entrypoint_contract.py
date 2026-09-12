"""Cross-entrypoint policy-parity contract tests (A20).

The same scenario is exercised through the actual adapters of every entry
point — Web HTTP, MCP tool dispatch, and the built-in agent service —
covering reads, owner eligibility, revisions, workflow, audits, and atomic
bulk transitions. No adapter under test is mocked away: HTTP goes through
the FastAPI app, MCP through the guarded ``mcp.call_tool``, and the agent
through ``AIService`` mutating methods.
"""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.models.audit_log import AuditLog
from app.models.project import Project
from app.models.user import User, UserKind
from app.models.work_item import WorkItem
import mcp_server.tools  # noqa: F401  (tool modules register policies)
from mcp_server.session import set_current_user as mcp_set_user
from mcp_server.server import mcp


@pytest.fixture(autouse=True)
def _patch_guard_session(db_session, monkeypatch):
    """Bind the guard AND the exercised tool modules to the test DB."""
    from contextlib import asynccontextmanager

    import mcp_server.session as session_mod
    from mcp_server.tools import work_items as wi_mod

    @asynccontextmanager
    async def _fake_session():
        yield db_session

    monkeypatch.setattr(session_mod, "get_db_session", _fake_session)
    monkeypatch.setattr(wi_mod, "get_db_session", _fake_session)


async def _client(app_instance):
    transport = ASGITransport(app=app_instance)
    return AsyncClient(transport=transport, base_url="http://testserver")


def _mcp_text(result) -> str:
    """Unwrap FastMCP's content-block result to plain text."""
    while (
        isinstance(result, (list, tuple))
        and result
        and not hasattr(result[0], "text")
        and not isinstance(result[0], str)
    ):
        result = result[0]
    if isinstance(result, (list, tuple)):
        return "".join(item.text if hasattr(item, "text") else str(item) for item in result)
    return str(result)


async def _web_create(db_session, app_client, seed_user, seed_project, payload):
    """Create a work item through the Web adapter bound to seed_user."""
    async with await _client(app_client) as c:
        return await c.post("/api/v1/work-items/", json={
            "project_id": str(seed_project.id), **payload,
        })


async def _world(db_session: AsyncSession, seed_user):
    """Project B (caller is an outsider) with one foreign item."""
    stranger = User(
        username=f"x-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    project_b = Project(
        name=f"B-{uuid.uuid4().hex[:6]}",
        key=f"B{uuid.uuid4().hex[:5].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(project_b)
    await db_session.flush()
    foreign_item = WorkItem(
        title="not yours", project_id=project_b.id, reporter_id=stranger.id
    )
    db_session.add(foreign_item)
    await db_session.flush()
    return project_b, foreign_item


@pytest.mark.asyncio
async def test_read_deny_parity(db_session, app_client, seed_user, seed_project):
    """同身份读取他人项目事项：Web 与 MCP 同为拒绝，不泄露内容。"""
    project_b, foreign_item = await _world(db_session, seed_user)

    async with await _client(app_client) as c:
        web = await c.get(f"/api/v1/work-items/{foreign_item.id}")
    assert web.status_code == 403

    mcp_set_user(seed_user)
    mcp_result = await mcp.call_tool(
        "get_work_item", {"item_id": str(foreign_item.id)}
    )
    assert "错误" in _mcp_text(mcp_result)


@pytest.mark.asyncio
async def test_owner_eligibility_parity(db_session, app_client, seed_user, seed_project):
    """agent owner 通过 Web、MCP、内置 Agent 三个入口全部被拒绝。"""
    agent = User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        user_kind=UserKind.agent.value,
    )
    db_session.add(agent)
    await db_session.flush()

    # Web.
    async with await _client(app_client) as c:
        web = await c.post("/api/v1/work-items/", json={
            "title": "agent owned web",
            "project_id": str(seed_project.id),
            "owner_id": str(agent.id),
        })
    assert web.status_code == 400
    assert "人类成员" in web.json()["detail"]

    # MCP.
    mcp_set_user(seed_user)
    mcp_result = await mcp.call_tool("create_work_item", {
        "title": "agent owned mcp",
        "project_id": str(seed_project.id),
        "owner_id": str(agent.id),
    })
    assert "人类成员" in _mcp_text(mcp_result)

    # Built-in agent: assign an agent-kind user to a plain item.
    svc = AIService(db=db_session, current_user=seed_user)
    item = WorkItem(
        title="assign target", project_id=seed_project.id,
        reporter_id=seed_user.id,
    )
    db_session.add(item)
    await db_session.flush()
    assigned = await svc.assign_work_item(
        work_item_id=str(item.id), assignee_id=str(agent.id)
    )
    assert "人类成员" in assigned["error"]

    rows = (
        await db_session.execute(
            select(WorkItem).where(WorkItem.owner_id == agent.id)
        )
    ).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_workflow_rejection_parity(db_session, app_client, seed_user, seed_project):
    """closed -> in_progress 在三个入口一致拒绝且状态不变。"""
    item = WorkItem(
        title="parity workflow",
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        status="done",
    )
    db_session.add(item)
    await db_session.flush()
    item_id = str(item.id)

    # Web.
    async with await _client(app_client) as c:
        web = await c.put(
            f"/api/v1/work-items/{item_id}", json={"status": "in_progress"}
        )
    assert web.status_code == 422

    # MCP.
    mcp_set_user(seed_user)
    mcp_result = await mcp.call_tool(
        "transition_work_item", {"item_id": item_id, "new_status": "in_progress"}
    )
    assert "错误" in _mcp_text(mcp_result)

    # Built-in agent.
    svc = AIService(db=db_session, current_user=seed_user)
    agent_result = await svc.update_work_item_status(
        work_item_id=item_id, new_status="in_progress"
    )
    assert "error" in agent_result

    # Final fact: status unchanged, revision never advanced.
    row = await db_session.get(WorkItem, item.id)
    await db_session.refresh(row)
    assert row.status == "done"
    assert row.revision == 1


@pytest.mark.asyncio
async def test_atomic_bulk_parity_web_and_mcp(db_session, app_client, seed_user, seed_project):
    """原子批量：MCP 与 Web 一样，一个非法目标整体不动。"""
    items = []
    for index in range(2):
        item = WorkItem(
            title=f"bulk parity {index}",
            project_id=seed_project.id,
            reporter_id=seed_user.id,
        )
        db_session.add(item)
        items.append(item)
    await db_session.flush()

    # MCP: one nonexistent target blocks the whole batch.
    mcp_set_user(seed_user)
    result = await mcp.call_tool("bulk_transition_work_items", {
        "item_ids": [str(items[0].id), str(uuid.uuid4())],
        "new_status": "needs_review",
    })
    assert "errors" in _mcp_text(result)

    # Web: the dedicated atomic endpoint behaves identically.
    async with await _client(app_client) as c:
        web = await c.put("/api/v1/work-items/bulk/status", json={
            "ids": [str(items[1].id), str(uuid.uuid4())],
            "status": "needs_review",
        })
    assert web.status_code == 422

    for item in items:
        row = await db_session.get(WorkItem, item.id)
        await db_session.refresh(row)
        assert row.status != "needs_review"


@pytest.mark.asyncio
async def test_audit_entrypoint_parity(db_session, app_client, seed_user, seed_project):
    """三个入口各自写入 entrypoint 正确的创建审计，业务结果一致。"""
    # Web.
    async with await _client(app_client) as c:
        web = await c.post("/api/v1/work-items/", json={
            "title": "parity web", "project_id": str(seed_project.id),
        })
    assert web.status_code == 201

    # MCP.
    mcp_set_user(seed_user)
    await mcp.call_tool("create_work_item", {
        "title": "parity mcp", "project_id": str(seed_project.id),
    })

    # Agent.
    svc = AIService(db=db_session, current_user=seed_user)
    await svc.create_work_item(title="parity agent", project_id=str(seed_project.id))

    for title, entrypoint in (
        ("parity web", "http"),
        ("parity mcp", "mcp"),
        ("parity agent", "agent"),
    ):
        row = (
            await db_session.execute(
                select(WorkItem).where(WorkItem.title == title)
            )
        ).scalar_one()
        entry = (
            await db_session.execute(
                select(AuditLog).where(
                    AuditLog.action == "work_item.create",
                    AuditLog.entity_id == str(row.id),
                )
            )
        ).scalar_one()
        import json as _json

        assert _json.loads(entry.changes)["entrypoint"] == entrypoint
        assert entry.actor_type == seed_user.actor_type
        assert row.reporter_id == seed_user.id
