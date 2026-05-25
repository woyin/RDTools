"""Tests for Wiki MCP tools."""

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

    import mcp_server.tools.wiki as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


async def _create_wiki_space(db_session, seed_project):
    from app.models.wiki import WikiSpace

    space = WikiSpace(
        project_id=seed_project.id,
        name="测试空间",
    )
    db_session.add(space)
    await db_session.flush()
    await db_session.refresh(space)
    return space


async def _create_wiki_page(db_session, space, user):
    from app.models.wiki import WikiPage

    page = WikiPage(
        space_id=space.id,
        title="测试页面",
        content="页面内容",
        author_id=user.id,
    )
    db_session.add(page)
    await db_session.flush()
    await db_session.refresh(page)
    return page


@pytest.mark.asyncio
async def test_list_wiki_pages(db_session, seed_user, seed_project):
    from mcp_server.tools.wiki import list_wiki_pages

    space = await _create_wiki_space(db_session, seed_project)
    result = await list_wiki_pages(space_id=str(space.id))
    data = json.loads(result)
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_get_wiki_page(db_session, seed_user, seed_project):
    from mcp_server.tools.wiki import get_wiki_page

    space = await _create_wiki_space(db_session, seed_project)
    page = await _create_wiki_page(db_session, space, seed_user)

    result = await get_wiki_page(page_id=str(page.id))
    assert "测试页面" in result
