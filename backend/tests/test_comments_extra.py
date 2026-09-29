"""Extra coverage tests for app.comments.router (parent validation, delete branches)."""

import uuid

import httpx
import pytest

from app.models.comment import Comment
from app.models.user import User
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _seed_issue(db_session, project_id, reporter_id):
    """JR-M06: the comment target is now a bug-type work item; comments
    posted with entity_type="issue" resolve the item's id directly
    (legacy compatibility path in entity_scope)."""
    issue = WorkItem(
        project_id=project_id,
        type="bug",
        title="comment target",
        status="needs_triage",
        reporter_id=reporter_id,
    )
    db_session.add(issue)
    await db_session.flush()
    await db_session.refresh(issue)
    return issue


@pytest.mark.asyncio
async def test_reply_with_valid_parent(db_session, app_client, seed_user, seed_project):
    issue = await _seed_issue(db_session, seed_project.id, seed_user.id)
    async with await _client(app_client) as c:
        base = f"/api/v1/comments/?entity_type=issue&entity_id={issue.id}"
        r = await c.post(base, json={"content": "主评论"})
        assert r.status_code == 201
        parent_id = r.json()["id"]

        r = await c.post(base, json={"content": "回复", "parent_id": parent_id})
        assert r.status_code == 201
        assert r.json()["parent_id"] == parent_id


@pytest.mark.asyncio
async def test_reply_parent_not_found(db_session, app_client, seed_user, seed_project):
    issue = await _seed_issue(db_session, seed_project.id, seed_user.id)
    async with await _client(app_client) as c:
        base = f"/api/v1/comments/?entity_type=issue&entity_id={issue.id}"
        r = await c.post(base, json={"content": "回复", "parent_id": str(uuid.uuid4())})
        assert r.status_code == 400
        assert r.json()["detail"] == "父评论不属于当前实体"


@pytest.mark.asyncio
async def test_reply_parent_belongs_to_other_entity(db_session, app_client, seed_user, seed_project):
    issue_a = await _seed_issue(db_session, seed_project.id, seed_user.id)
    issue_b = await _seed_issue(db_session, seed_project.id, seed_user.id)
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/comments/?entity_type=issue&entity_id={issue_b.id}",
            json={"content": "B 的评论"},
        )
        assert r.status_code == 201
        foreign_parent = r.json()["id"]

        r = await c.post(
            f"/api/v1/comments/?entity_type=issue&entity_id={issue_a.id}",
            json={"content": "回复", "parent_id": foreign_parent},
        )
        assert r.status_code == 400


@pytest.mark.asyncio
async def test_delete_comment_not_found(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.delete(f"/api/v1/comments/{uuid.uuid4()}")
        assert r.status_code == 404
        assert r.json()["detail"] == "评论不存在"


@pytest.mark.asyncio
async def test_delete_own_comment(db_session, app_client, seed_user, seed_project):
    issue = await _seed_issue(db_session, seed_project.id, seed_user.id)
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/comments/?entity_type=issue&entity_id={issue.id}",
            json={"content": "待删除"},
        )
        comment_id = r.json()["id"]
        r = await c.delete(f"/api/v1/comments/{comment_id}")
        assert r.status_code == 204


@pytest.mark.asyncio
async def test_delete_other_users_comment_forbidden(db_session, app_client, seed_user, seed_project):
    issue = await _seed_issue(db_session, seed_project.id, seed_user.id)
    other = User(username=f"other-{uuid.uuid4().hex[:8]}",
                 email=f"{uuid.uuid4().hex[:8]}@example.test")
    db_session.add(other)
    await db_session.flush()
    await db_session.refresh(other)

    comment = Comment(
        entity_type="issue", entity_id=issue.id,
        author_id=other.id, content="别人的评论",
    )
    db_session.add(comment)
    await db_session.flush()
    await db_session.refresh(comment)

    async with await _client(app_client) as c:
        r = await c.delete(f"/api/v1/comments/{comment.id}")
        assert r.status_code == 403
        assert r.json()["detail"] == "只能删除自己的评论"


@pytest.mark.asyncio
async def test_admin_can_delete_other_users_comment(db_session, app_client, seed_user, seed_project):
    issue = await _seed_issue(db_session, seed_project.id, seed_user.id)
    other = User(username=f"other-{uuid.uuid4().hex[:8]}",
                 email=f"{uuid.uuid4().hex[:8]}@example.test")
    db_session.add(other)
    await db_session.flush()
    await db_session.refresh(other)

    comment = Comment(
        entity_type="issue", entity_id=issue.id,
        author_id=other.id, content="别人的评论",
    )
    db_session.add(comment)
    await db_session.flush()
    await db_session.refresh(comment)

    # The auth override returns this same instance; promote it to admin.
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.delete(f"/api/v1/comments/{comment.id}")
        assert r.status_code == 204
