"""Wiki API tests: spaces, pages, comments, search."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_wiki_space_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create
        r = await c.post("/api/v1/wiki/spaces", json={
            "name": "Docs", "project_id": pid,
        })
        assert r.status_code == 201
        sid = r.json()["id"]

        # List
        r = await c.get(f"/api/v1/wiki/spaces?project_id={pid}")
        assert r.status_code == 200
        assert any(s["id"] == sid for s in r.json())

        # Get
        r = await c.get(f"/api/v1/wiki/spaces/{sid}")
        assert r.status_code == 200
        assert r.json()["name"] == "Docs"

        # Update
        r = await c.put(f"/api/v1/wiki/spaces/{sid}", json={"name": "Documentation"})
        assert r.status_code == 200
        assert r.json()["name"] == "Documentation"


@pytest.mark.asyncio
async def test_wiki_page_create_and_list(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create space first
        r = await c.post("/api/v1/wiki/spaces", json={
            "name": "Space1", "project_id": pid,
        })
        sid = r.json()["id"]

        # Create page
        r = await c.post("/api/v1/wiki/pages", json={
            "space_id": sid, "title": "Getting Started", "content": "Hello",
        })
        assert r.status_code == 201
        page_id = r.json()["id"]

        # List pages
        r = await c.get(f"/api/v1/wiki/pages?space_id={sid}")
        assert r.status_code == 200
        assert any(p["id"] == page_id for p in r.json())

        # Update page
        r = await c.put(f"/api/v1/wiki/pages/{page_id}", json={
            "content": "Updated content", "edit_summary": "init",
        })
        assert r.status_code == 200
        assert r.json()["content"] == "Updated content"


@pytest.mark.asyncio
async def test_wiki_comment_create_and_list(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/wiki/spaces", json={
            "name": "Space2", "project_id": pid,
        })
        sid = r.json()["id"]

        r = await c.post("/api/v1/wiki/pages", json={
            "space_id": sid, "title": "Page2",
        })
        page_id = r.json()["id"]

        r = await c.post(f"/api/v1/wiki/pages/{page_id}/comments", json={
            "content": "Great page",
        })
        assert r.status_code == 201

        r = await c.get(f"/api/v1/wiki/pages/{page_id}/comments")
        assert r.status_code == 200
        assert any(c["content"] == "Great page" for c in r.json())


@pytest.mark.asyncio
async def test_wiki_search(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/wiki/spaces", json={
            "name": "Space3", "project_id": pid,
        })
        sid = r.json()["id"]

        await c.post("/api/v1/wiki/pages", json={
            "space_id": sid, "title": "Unique Search Title XYZ", "content": "body",
        })

        r = await c.get(f"/api/v1/wiki/search?q=Unique%20Search&project_id={pid}")
        assert r.status_code == 200
        assert len(r.json()) >= 1


@pytest.mark.asyncio
async def test_wiki_space_delete(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/wiki/spaces", json={
            "name": "ToDelete", "project_id": pid,
        })
        sid = r.json()["id"]

        r = await c.delete(f"/api/v1/wiki/spaces/{sid}")
        assert r.status_code == 204

        r = await c.get(f"/api/v1/wiki/spaces/{sid}")
        assert r.status_code == 404
