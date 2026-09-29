"""JR-U02: @mentions — parsing, member filtering, and mention notifications.

Mentions of non-project-members never notify; editing content only notifies
newly added mentions; repeated saves never re-notify.
"""

import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.mentions.service import extract_mention_ids, notify_new_mentions
from app.models.notification import Notification
from app.models.team import ProjectMember
from app.models.user import User


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _member(db: AsyncSession, project_id) -> User:
    user = User(
        username=f"m-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    db.add(ProjectMember(project_id=project_id, user_id=user.id, role="member"))
    await db.flush()
    return user


def mention(user: User) -> str:
    return f"@[{user.full_name or user.username}](user:{user.id})"


async def _notifications_for(db: AsyncSession, user_id) -> list[Notification]:
    result = await db.execute(
        select(Notification).where(Notification.recipient_id == user_id)
    )
    return list(result.scalars().all())


def test_extract_mention_ids_parsing():
    a, b = uuid.uuid4(), uuid.uuid4()
    text = f"hi @[甲](user:{a}) and @[乙](user:{b}) again @[甲](user:{a})"
    assert extract_mention_ids(text) == [a, b]  # ordered, deduplicated
    assert extract_mention_ids("@[坏的](user:not-a-uuid)") == []
    assert extract_mention_ids("no mentions here") == []
    assert extract_mention_ids(None) == []


@pytest.mark.asyncio
async def test_comment_mention_notifies_member_but_not_actor(
    db_session, app_client, seed_user, seed_project
):
    member = await _member(db_session, seed_project.id)
    async with await _client(app_client) as c:
        wi = (
            await c.post(
                "/api/v1/work-items/",
                json={"title": "提及目标", "project_id": str(seed_project.id)},
            )
        ).json()
        base = f"/api/v1/comments/?entity_type=work_item&entity_id={wi['id']}"
        content = f"请 {mention(member)} 关注，也 {mention(seed_user)} 看看"
        r = await c.post(base, json={"content": content})
        assert r.status_code == 201

    assert len(await _notifications_for(db_session, member.id)) == 1
    # The actor (project owner, a resolvable member) never notifies themselves.
    assert await _notifications_for(db_session, seed_user.id) == []


@pytest.mark.asyncio
async def test_comment_mention_of_non_member_produces_no_notification(
    db_session, app_client, seed_user, seed_project
):
    outsider = User(
        username=f"x-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        is_active=True,
    )
    db_session.add(outsider)
    await db_session.flush()
    async with await _client(app_client) as c:
        wi = (
            await c.post(
                "/api/v1/work-items/",
                json={"title": "无关联提及", "project_id": str(seed_project.id)},
            )
        ).json()
        base = f"/api/v1/comments/?entity_type=work_item&entity_id={wi['id']}"
        r = await c.post(base, json={"content": f"看看 {mention(outsider)}"})
        assert r.status_code == 201
    assert await _notifications_for(db_session, outsider.id) == []


@pytest.mark.asyncio
async def test_comment_edit_notifies_only_new_mentions(
    db_session, app_client, seed_user, seed_project
):
    member_a = await _member(db_session, seed_project.id)
    member_b = await _member(db_session, seed_project.id)
    async with await _client(app_client) as c:
        wi = (
            await c.post(
                "/api/v1/work-items/",
                json={"title": "编辑提及", "project_id": str(seed_project.id)},
            )
        ).json()
        base = f"/api/v1/comments/?entity_type=work_item&entity_id={wi['id']}"
        created = (await c.post(base, json={"content": f"第一版 {mention(member_a)}"})).json()

        # Editing while keeping the old mention must not re-notify member_a;
        # the newly added member_b gets exactly one.
        r = await c.patch(
            f"/api/v1/comments/{created['id']}",
            json={"content": f"第二版 {mention(member_a)} {mention(member_b)}"},
        )
        assert r.status_code == 200
        assert r.json()["content"].startswith("第二版")

        # Removing a mention notifies nobody.
        await c.patch(
            f"/api/v1/comments/{created['id']}",
            json={"content": "第三版，谁也不提"},
        )

    assert len(await _notifications_for(db_session, member_a.id)) == 1
    assert len(await _notifications_for(db_session, member_b.id)) == 1


@pytest.mark.asyncio
async def test_description_update_mentions_notify_once(
    db_session, app_client, seed_user, seed_project
):
    member = await _member(db_session, seed_project.id)
    text = f"描述提及 {mention(member)}"
    async with await _client(app_client) as c:
        wi = (
            await c.post(
                "/api/v1/work-items/",
                json={"title": "描述提及", "project_id": str(seed_project.id)},
            )
        ).json()
        r = await c.put(
            f"/api/v1/work-items/{wi['id']}",
            json={"description": text, "expected_revision": wi["revision"]},
        )
        assert r.status_code == 200
        first = len(await _notifications_for(db_session, member.id))
        assert first == 1

        # Saving the same content again must not duplicate the notification.
        r = await c.put(
            f"/api/v1/work-items/{wi['id']}",
            json={"description": text, "expected_revision": r.json()["revision"]},
        )
        assert r.status_code == 200
        assert len(await _notifications_for(db_session, member.id)) == 1

        # An unrelated field change notifies nobody.
        r = await c.put(
            f"/api/v1/work-items/{wi['id']}",
            json={"title": "只改标题", "expected_revision": r.json()["revision"]},
        )
        assert r.status_code == 200
        assert len(await _notifications_for(db_session, member.id)) == 1


@pytest.mark.asyncio
async def test_notify_new_mentions_counts_created(db_session, seed_user, seed_project):
    member = await _member(db_session, seed_project.id)
    created = await notify_new_mentions(
        db_session,
        project_id=seed_project.id,
        old_text="",
        new_text=f" @{mention(member)} @{mention(member)}",
        actor=seed_user,
        entity_label="测试",
    )
    assert created == 1
