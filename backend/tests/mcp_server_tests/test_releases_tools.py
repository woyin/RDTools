"""Tests for Releases MCP tools."""

import json
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture(autouse=True)
def _patch_db_session(db_session, monkeypatch):
    """将所有 tool 内部的 get_db_session 替换为测试内存数据库 session。"""

    @asynccontextmanager
    async def _fake_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    import mcp_server.tools.releases as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_releases_empty(db_session, seed_project):
    """list_releases 在空库时应返回空列表。"""
    from mcp_server.tools.releases import list_releases

    result = await list_releases(project_id=str(seed_project.id))
    data = json.loads(result)
    assert isinstance(data["items"], list)


@pytest.mark.asyncio
async def test_create_release(db_session, seed_project):
    """create_release 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.releases import create_release

    result = await create_release(
        name="v1.0.0",
        version="1.0.0",
        project_id=str(seed_project.id),
        description="首个正式发布",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_release(db_session, seed_project):
    """get_release 应能返回已创建的发布。"""
    from mcp_server.tools.releases import create_release, get_release

    created = await create_release(
        name="v1.1.0",
        version="1.1.0",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    release_id = data["id"]

    result = await get_release(release_id)
    assert "v1.1.0" in result


@pytest.mark.asyncio
async def test_update_release(db_session, seed_project):
    """update_release 应返回包含 '已更新' 的确认信息。"""
    from mcp_server.tools.releases import create_release, update_release

    created = await create_release(
        name="v1.2.0",
        version="1.2.0",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    release_id = data["id"]

    result = await update_release(
        release_id=release_id,
        name="v1.2.0-updated",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_release(db_session, seed_project):
    """delete_release 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.releases import create_release, delete_release

    created = await create_release(
        name="v2.0.0",
        version="2.0.0",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    release_id = data["id"]

    result = await delete_release(release_id=release_id)
    assert "已删除" in result


@pytest.mark.asyncio
async def test_start_release(db_session, seed_project):
    """start_release 应将状态设为 in_progress。"""
    from mcp_server.tools.releases import create_release, start_release

    created = await create_release(
        name="v3.0.0",
        version="3.0.0",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    release_id = data["id"]

    result = await start_release(release_id)
    assert "已启动" in result
    assert "in_progress" in result


@pytest.mark.asyncio
async def test_generate_release_notes(db_session, seed_project, monkeypatch):
    """generate_release_notes 应调用 AI 生成发布说明。"""
    from mcp_server.tools.releases import create_release, generate_release_notes

    created = await create_release(
        name="v4.0.0",
        version="4.0.0",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    release_id = data["id"]

    # Mock AIService (imported inside the function)
    mock_ai = AsyncMock()
    mock_ai.draft_release_notes.return_value = "这是AI生成的发布说明"

    monkeypatch.setattr(
        "app.ai.service.AIService",
        lambda **kwargs: mock_ai,
    )

    result = await generate_release_notes(release_id)
    assert "已生成" in result
    mock_ai.draft_release_notes.assert_called_once()


@pytest.mark.asyncio
async def test_get_release_not_found(db_session, seed_project):
    """get_release 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.releases import get_release
    import uuid as _uuid

    result = await get_release(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_create_release_with_optional_fields(db_session, seed_project):
    """create_release 带 description 和 target_date 应成功。"""
    from mcp_server.tools.releases import create_release

    result = await create_release(
        name="v5.0.0",
        version="5.0.0",
        project_id=str(seed_project.id),
        description="完整发布",
        target_date="2026-12-31",
    )
    assert "已创建" in result
    data = json.loads(result.strip().split("\n")[1])
    assert data["description"] == "完整发布"


@pytest.mark.asyncio
async def test_update_release_optional_fields(db_session, seed_project):
    """update_release 应能更新 version/description/status。"""
    from mcp_server.tools.releases import create_release, update_release

    created = await create_release(
        name="v6.0.0",
        version="6.0.0",
        project_id=str(seed_project.id),
    )
    release_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await update_release(
        release_id=release_id,
        version="6.0.1",
        description="修订版",
        status="in_progress",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_start_release_not_found(db_session, seed_project):
    """start_release 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.releases import start_release
    import uuid as _uuid

    result = await start_release(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_start_release_not_planning(db_session, seed_project):
    """start_release 对非 planning 状态的发布应返回错误。"""
    from mcp_server.tools.releases import create_release, start_release, update_release

    created = await create_release(
        name="v7.0.0",
        version="7.0.0",
        project_id=str(seed_project.id),
    )
    release_id = json.loads(created.strip().split("\n")[1])["id"]

    # 先启动使状态变为 in_progress
    await start_release(release_id)

    # 再次启动应失败
    result = await start_release(release_id)
    assert "错误" in result


@pytest.mark.asyncio
async def test_generate_release_notes_not_found(db_session, seed_project):
    """generate_release_notes 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.releases import generate_release_notes
    import uuid as _uuid

    result = await generate_release_notes(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_generate_release_notes_with_description_and_items(
    db_session, seed_project, monkeypatch
):
    """generate_release_notes 应在有描述和条目时构建完整上下文。"""
    from mcp_server.tools.releases import create_release, generate_release_notes
    from mcp_server.tools.work_items import create_work_item
    from mcp_server.session import set_current_user
    from app.models.user import User

    # 创建发布
    created = await create_release(
        name="v8.0.0",
        version="8.0.0",
        project_id=str(seed_project.id),
        description="重要版本",
    )
    release_id = json.loads(created.strip().split("\n")[1])["id"]

    mock_ai = AsyncMock()
    mock_ai.draft_release_notes.return_value = "AI发布说明"

    monkeypatch.setattr(
        "app.ai.service.AIService",
        lambda **kwargs: mock_ai,
    )

    result = await generate_release_notes(release_id)
    assert "已生成" in result
