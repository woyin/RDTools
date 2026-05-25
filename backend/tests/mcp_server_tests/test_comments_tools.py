"""Tests for Comments MCP tools."""

import json
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from mcp_server.session import set_current_user


@pytest.fixture(autouse=True)
def _patch_db_session(db_session, monkeypatch):
    @asynccontextmanager
    async def _fake_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    import mcp_server.tools.comments as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_comments_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.comments import list_comments

    result = await list_comments(
        entity_type="requirement",
        entity_id=str(seed_project.id),
    )
    data = json.loads(result)
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_create_comment(db_session, seed_user, seed_project):
    from mcp_server.tools.comments import create_comment

    set_current_user(seed_user)
    result = await create_comment(
        entity_type="requirement",
        entity_id=str(seed_project.id),
        content="这是一条评论",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_update_comment(db_session, seed_user, seed_project):
    from mcp_server.tools.comments import create_comment, update_comment

    set_current_user(seed_user)
    created = await create_comment(
        entity_type="requirement",
        entity_id=str(seed_project.id),
        content="原始评论",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    comment_id = data["id"]

    result = await update_comment(comment_id=comment_id, content="更新后评论")
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_comment(db_session, seed_user, seed_project):
    from mcp_server.tools.comments import create_comment, delete_comment

    set_current_user(seed_user)
    created = await create_comment(
        entity_type="requirement",
        entity_id=str(seed_project.id),
        content="待删除评论",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    comment_id = data["id"]

    result = await delete_comment(comment_id=comment_id)
    assert "已删除" in result
