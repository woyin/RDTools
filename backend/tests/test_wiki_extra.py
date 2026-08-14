"""Extra wiki router tests: tree, versions, 404 branches, comment deletion rules."""

import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.deps import get_current_user
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User
from app.models.wiki import WikiPage


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _make_space(c, project_id, name="Space"):
    r = await c.post(
        "/api/v1/wiki/spaces",
        json={"name": name, "project_id": str(project_id)},
    )
    assert r.status_code == 201
    return r.json()["id"]


async def _make_page(c, space_id, title="Page", content="Body", parent_id=None):
    body = {"space_id": space_id, "title": title, "content": content}
    if parent_id is not None:
        body["parent_id"] = str(parent_id)
    r = await c.post("/api/v1/wiki/pages", json=body)
    assert r.status_code == 201
    return r.json()["id"]


@pytest.mark.asyncio
async def test_page_tree_nested_and_sorted(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        sid = await _make_space(c, seed_project.id)
        root = await _make_page(c, sid, title="Root")
        child_b = await _make_page(c, sid, title="ChildB", parent_id=root)
        child_a = await _make_page(c, sid, title="ChildA", parent_id=root)
        await _make_page(c, sid, title="Grandchild", parent_id=child_a)

        # Give children distinct sort orders (content unchanged -> no new version)
        r = await c.put(f"/api/v1/wiki/pages/{child_a}", json={"sort_order": 1})
        assert r.status_code == 200
        r = await c.put(f"/api/v1/wiki/pages/{child_b}", json={"sort_order": 2})
        assert r.status_code == 200

        # Warm the session identity map: the tree endpoint serializes
        # page.children lazily, which requires the collections to be loaded.
        # Keep strong references so the instances are not garbage-collected
        # (the identity map only holds weak references) before the request.
        warmed = (
            await db_session.execute(
                select(WikiPage).options(selectinload(WikiPage.children))
            )
        ).scalars().all()
        assert len(warmed) == 4

        r = await c.get("/api/v1/wiki/pages/tree", params={"space_id": sid})
        assert r.status_code == 200
        assert warmed  # keep alive until serialization finished
        tree = r.json()
        assert len(tree) == 1
        node = tree[0]
        assert node["id"] == root
        assert node["author_name"]
        titles = [ch["title"] for ch in node["children"]]
        assert titles == ["ChildA", "ChildB"]
        child_a_node = node["children"][0]
        assert [g["title"] for g in child_a_node["children"]] == ["Grandchild"]


@pytest.mark.asyncio
async def test_page_tree_unknown_space_404(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        r = await c.get(
            "/api/v1/wiki/pages/tree", params={"space_id": str(uuid.uuid4())}
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_list_pages_unknown_space_404(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        r = await c.get(
            "/api/v1/wiki/pages", params={"space_id": str(uuid.uuid4())}
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_create_page_unknown_space_404(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/wiki/pages",
            json={"space_id": str(uuid.uuid4()), "title": "X"},
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_space_update_and_delete_404(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        missing = str(uuid.uuid4())
        r = await c.put(f"/api/v1/wiki/spaces/{missing}", json={"name": "N"})
        assert r.status_code == 404
        r = await c.delete(f"/api/v1/wiki/spaces/{missing}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_get_page_and_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        sid = await _make_space(c, seed_project.id)
        page_id = await _make_page(c, sid, title="Readable")

        r = await c.get(f"/api/v1/wiki/pages/{page_id}")
        assert r.status_code == 200
        body = r.json()
        assert body["title"] == "Readable"
        assert body["author_name"]

        r = await c.get(f"/api/v1/wiki/pages/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_update_page_404(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        r = await c.put(
            f"/api/v1/wiki/pages/{uuid.uuid4()}", json={"title": "Nope"}
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_page_archives_and_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        sid = await _make_space(c, seed_project.id)
        page_id = await _make_page(c, sid, title="Doomed")

        r = await c.delete(f"/api/v1/wiki/pages/{page_id}")
        assert r.status_code == 204

        # Archived pages are excluded from list and tree
        r = await c.get("/api/v1/wiki/pages", params={"space_id": sid})
        assert r.json() == []
        r = await c.get("/api/v1/wiki/pages/tree", params={"space_id": sid})
        assert r.json() == []

        r = await c.delete(f"/api/v1/wiki/pages/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_page_versions_flow(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        sid = await _make_space(c, seed_project.id)
        page_id = await _make_page(c, sid, content="v1 content")

        r = await c.put(
            f"/api/v1/wiki/pages/{page_id}",
            json={"content": "v2 content", "edit_summary": "second"},
        )
        assert r.status_code == 200

        # List versions: newest first, editor_name populated
        r = await c.get(f"/api/v1/wiki/pages/{page_id}/versions")
        assert r.status_code == 200
        versions = r.json()
        assert [v["version_number"] for v in versions] == [2, 1]
        assert versions[0]["edit_summary"] == "second"
        assert versions[0]["editor_name"]

        # Fetch a single version
        vid = versions[1]["id"]
        r = await c.get(f"/api/v1/wiki/pages/{page_id}/versions/{vid}")
        assert r.status_code == 200
        assert r.json()["version_number"] == 1

        # Unknown version id -> 404
        r = await c.get(
            f"/api/v1/wiki/pages/{page_id}/versions/{uuid.uuid4()}"
        )
        assert r.status_code == 404

        # Unknown page id -> 404 from project lookup
        r = await c.get(f"/api/v1/wiki/pages/{uuid.uuid4()}/versions")
        assert r.status_code == 404
        r = await c.get(
            f"/api/v1/wiki/pages/{uuid.uuid4()}/versions/{uuid.uuid4()}"
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_comments_unknown_page_404(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        missing = str(uuid.uuid4())
        r = await c.post(
            f"/api/v1/wiki/pages/{missing}/comments", json={"content": "hi"}
        )
        assert r.status_code == 404
        r = await c.get(f"/api/v1/wiki/pages/{missing}/comments")
        assert r.status_code == 404
        r = await c.delete(f"/api/v1/wiki/comments/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_comment_own_vs_others(db_session, app_client, seed_project, seed_user):
    other = User(username="commenter-x", email="commenter-x@example.test")
    db_session.add(other)
    await db_session.flush()
    db_session.add(
        ProjectMember(
            project_id=seed_project.id, user_id=other.id, role="member"
        )
    )
    await db_session.flush()

    async with await _client(app_client) as c:
        sid = await _make_space(c, seed_project.id)
        page_id = await _make_page(c, sid)

        r = await c.post(
            f"/api/v1/wiki/pages/{page_id}/comments", json={"content": "mine"}
        )
        assert r.status_code == 201
        own_comment_id = r.json()["id"]

        # Switch identity to the other member and let them comment
        async def override_other():
            return other

        app_client.dependency_overrides[get_current_user] = override_other
        r = await c.post(
            f"/api/v1/wiki/pages/{page_id}/comments", json={"content": "theirs"}
        )
        assert r.status_code == 201
        other_comment_id = r.json()["id"]

        # Back to seed_user: deleting someone else's comment is forbidden
        async def override_seed():
            return seed_user

        app_client.dependency_overrides[get_current_user] = override_seed
        r = await c.delete(f"/api/v1/wiki/comments/{other_comment_id}")
        assert r.status_code == 403

        # Deleting own comment succeeds
        r = await c.delete(f"/api/v1/wiki/comments/{own_comment_id}")
        assert r.status_code == 204


@pytest.mark.asyncio
async def test_non_member_space_access_forbidden(db_session, app_client, seed_project, seed_user):
    outsider = User(username="outsider-w", email="outsider-w@example.test")
    db_session.add(outsider)
    await db_session.flush()

    async with await _client(app_client) as c:
        sid = await _make_space(c, seed_project.id)

        async def override_outsider():
            return outsider

        app_client.dependency_overrides[get_current_user] = override_outsider
        try:
            r = await c.get(f"/api/v1/wiki/spaces/{sid}")
            assert r.status_code == 403
            r = await c.put(f"/api/v1/wiki/spaces/{sid}", json={"name": "Evil"})
            assert r.status_code == 403
            r = await c.delete(f"/api/v1/wiki/spaces/{sid}")
            assert r.status_code == 403
        finally:
            app_client.dependency_overrides.clear()
