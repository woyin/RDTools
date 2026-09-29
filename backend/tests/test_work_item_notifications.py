"""JR-U08: watchers and work item notification events."""

import uuid

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.deps import get_current_user
from app.main import app
from app.models.notification import Notification
from app.models.team import ProjectMember
from app.models.user import User
from app.models.watch import Watch


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _watch_rows(db, user_id, entity_id):
    result = await db.execute(
        select(Watch).where(
            Watch.user_id == user_id,
            Watch.entity_type == "work_item",
            Watch.entity_id == entity_id,
        )
    )
    return result.scalars().all()


async def _notifications_for(db, user_id):
    result = await db.execute(
        select(Notification).where(Notification.recipient_id == user_id)
    )
    return list(result.scalars().all())


@pytest_asyncio.fixture
async def user_b(db_session):
    user = User(
        username=f"user-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def member_b(db_session, seed_project, user_b):
    db_session.add(
        ProjectMember(project_id=seed_project.id, user_id=user_b.id, role="member")
    )
    await db_session.flush()
    return user_b


@pytest.fixture
def client(app_client):
    return app_client


@pytest_asyncio.fixture
async def item(client, seed_project):
    async with await _client(client) as c:
        res = await c.post(
            "/api/v1/work-items",
            json={
                "title": "通知测试事项",
                "type": "task",
                "project_id": str(seed_project.id),
            },
        )
        assert res.status_code == 201, res.text
    return res.json()


@pytest.fixture
def mention_user_b(member_b):
    """Return callable that installs the current-user override for member_b."""

    def _install():
        async def _override():
            return member_b

        app.dependency_overrides[get_current_user] = _override

    return _install


@pytest.mark.asyncio
async def test_reporter_auto_watches_created_item(
    client, db_session, seed_user, item
):
    rows = await _watch_rows(db_session, seed_user.id, uuid.UUID(item["id"]))
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_assignment_notifies_new_owner_not_actor(
    client, db_session, seed_project, seed_user, member_b, item
):
    async with await _client(client) as c:
        res = await c.put(
            f"/api/v1/work-items/{item['id']}",
            json={"owner_id": str(member_b.id), "expected_revision": item["revision"]},
        )
        assert res.status_code == 200, res.text

    b_notes = await _notifications_for(db_session, member_b.id)
    assert len(b_notes) == 1
    assert "指派" in b_notes[0].title
    assert b_notes[0].related_entity_type == "work_item"
    # Actor (previous owner / reporter) gets nothing about their own action.
    assert await _notifications_for(db_session, seed_user.id) == []
    # New owner auto-watches.
    assert len(await _watch_rows(db_session, member_b.id, uuid.UUID(item["id"]))) == 1


@pytest.mark.asyncio
async def test_status_change_notifies_watchers_not_actor(
    client, db_session, seed_project, seed_user, member_b, item
):
    async with await _client(client) as c:
        await c.put(
            f"/api/v1/work-items/{item['id']}",
            json={"owner_id": str(member_b.id), "expected_revision": item["revision"]},
        )
        b_before = len(await _notifications_for(db_session, member_b.id))
        res = await c.patch(
            f"/api/v1/work-items/{item['id']}/status",
            json={"status": "in_progress", "expected_revision": item["revision"] + 1},
        )
        assert res.status_code == 200, res.text

    b_notes = await _notifications_for(db_session, member_b.id)
    assert len(b_notes) == b_before + 1
    assert b_notes[-1].mention_context == "work_item.status_changed"
    assert "状态" in b_notes[-1].message


@pytest.mark.asyncio
async def test_merged_changes_produce_single_notification(
    client, db_session, seed_project, seed_user, member_b, item
):
    async with await _client(client) as c:
        await c.put(
            f"/api/v1/work-items/{item['id']}",
            json={"owner_id": str(member_b.id), "expected_revision": item["revision"]},
        )
        res = await c.put(
            f"/api/v1/work-items/{item['id']}",
            json={
                "status": "in_progress",
                "priority": "high",
                "expected_revision": item["revision"] + 1,
            },
        )
        assert res.status_code == 200, res.text

    b_notes = await _notifications_for(db_session, member_b.id)
    updates = [n for n in b_notes if n.mention_context == "work_item.status_changed"]
    assert len(updates) == 1
    assert "状态" in updates[0].message and "priority" in updates[0].message


@pytest.mark.asyncio
async def test_comment_notifies_watchers_and_merges_mention(
    client, db_session, seed_project, seed_user, member_b, item
):
    # B watches (assignment auto-watch), then gets mentioned in a comment.
    async with await _client(client) as c:
        await c.put(
            f"/api/v1/work-items/{item['id']}",
            json={"owner_id": str(member_b.id), "expected_revision": item["revision"]},
        )
        b_before = len(await _notifications_for(db_session, member_b.id))
        res = await c.post(
            "/api/v1/comments",
            params={"entity_type": "work_item", "entity_id": item["id"]},
            json={"content": f"请看这里 @[B](user:{member_b.id})"},
        )
        assert res.status_code == 201, res.text

    b_notes = await _notifications_for(db_session, member_b.id)
    assert len(b_notes) == b_before + 1  # merged: mention only, not comment too
    assert b_notes[-1].mention_context == "mention.added"
    # The commenter auto-watches.
    assert len(await _watch_rows(db_session, seed_user.id, uuid.UUID(item["id"]))) == 1


@pytest.mark.asyncio
async def test_mention_in_description_notifies_and_auto_watches(
    client, db_session, seed_project, seed_user, member_b, item
):
    async with await _client(client) as c:
        res = await c.put(
            f"/api/v1/work-items/{item['id']}",
            json={
                "description": f"请处理 @[B](user:{member_b.id})",
                "expected_revision": item["revision"],
            },
        )
        assert res.status_code == 200, res.text

    b_notes = await _notifications_for(db_session, member_b.id)
    assert len(b_notes) == 1
    assert b_notes[0].mention_context == "mention.added"
    assert len(await _watch_rows(db_session, member_b.id, uuid.UUID(item["id"]))) == 1


@pytest.mark.asyncio
async def test_preference_disabled_blocks_in_app_channel(
    client, db_session, seed_project, seed_user, member_b, item
):
    async with await _client(client) as c:
        await c.put(
            f"/api/v1/work-items/{item['id']}",
            json={"owner_id": str(member_b.id), "expected_revision": item["revision"]},
        )
        # Disable the status-changed channel for B.
        async def _as_b():
            return member_b

        app.dependency_overrides[get_current_user] = _as_b
        res = await c.post(
            "/api/v1/notification-preferences",
            json={
                "user_id": str(member_b.id),
                "event_type": "work_item.status_changed",
                "enabled": False,
            },
        )
        assert res.status_code == 201, res.text
        b_before = len(await _notifications_for(db_session, member_b.id))

        async def _as_seed():
            return seed_user

        app.dependency_overrides[get_current_user] = _as_seed
        res = await c.patch(
            f"/api/v1/work-items/{item['id']}/status",
            json={"status": "in_progress", "expected_revision": item["revision"] + 1},
        )
        assert res.status_code == 200, res.text
    assert len(await _notifications_for(db_session, member_b.id)) == b_before


@pytest.mark.asyncio
async def test_sprint_lifecycle_notifies_members(
    client, db_session, seed_project, seed_user, member_b, item
):
    async with await _client(client) as c:
        res = await c.post(
            "/api/v1/sprints",
            json={"project_id": str(seed_project.id), "name": "Sprint 通知"},
        )
        assert res.status_code == 201, res.text
        sprint = res.json()
        res = await c.post(
            f"/api/v1/sprints/{sprint['id']}/items",
            json={"work_item_id": item["id"], "assignee_id": str(member_b.id)},
        )
        assert res.status_code == 201, res.text

        res = await c.post(f"/api/v1/sprints/{sprint['id']}/start")
        assert res.status_code == 200, res.text
        b_notes = await _notifications_for(db_session, member_b.id)
        assert any(n.mention_context == "sprint.started" for n in b_notes)

        res = await c.post(
            f"/api/v1/sprints/{sprint['id']}/complete",
            json={"move_unfinished": "backlog"},
        )
        assert res.status_code == 200, res.text
        b_notes = await _notifications_for(db_session, member_b.id)
        assert any(n.mention_context == "sprint.ended" for n in b_notes)


@pytest.mark.asyncio
async def test_unread_count_and_mark_read(
    client, db_session, seed_project, seed_user, member_b, item, mention_user_b
):
    async with await _client(client) as c:
        # Still acting as seed_user (override not yet installed).
        await c.put(
            f"/api/v1/work-items/{item['id']}",
            json={"owner_id": str(member_b.id), "expected_revision": item["revision"]},
        )
        # Now acting as B.
        mention_user_b()
        res = await c.get(
            "/api/v1/notifications/unread-count",
            params={"project_id": str(seed_project.id)},
        )
        assert res.status_code == 200
        assert res.json()["count"] == 1

        res = await c.get(
            "/api/v1/notifications", params={"project_id": str(seed_project.id)}
        )
        notification = res.json()[0]
        assert notification["read_at"] is None

        res = await c.post(f"/api/v1/notifications/{notification['id']}/read")
        assert res.status_code == 204
        res = await c.get(
            "/api/v1/notifications/unread-count",
            params={"project_id": str(seed_project.id)},
        )
        assert res.json()["count"] == 0
