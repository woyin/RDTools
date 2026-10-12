"""Extra coverage tests for app.notifications router and service.

Targets uncovered branches:
- router: update_channel (404 + success), send_notification recipient/channel
  validation (lines 119-137).
- service: no-channel, inactive-channel, email, unsupported-type,
  missing-target and slack payload branches.
"""

import uuid

import httpx
import pytest

from app.core.deps import get_current_user
from app.main import app
from app.models.notification import (
    Notification,
    NotificationChannel,
    NotificationChannelType,
    NotificationStatus,
)
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User
from app.notifications.service import (
    _build_http_payload,
    create_notification,
    deliver_notification,
)


def _make_client(app_client):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client),
        base_url="http://testserver",
    )


async def _act_as(user: User) -> None:
    """Install the current-user override so the app runs as ``user``."""

    async def _override():
        return user

    app.dependency_overrides[get_current_user] = _override


async def _make_user(db_session, suffix: str) -> User:
    user = User(
        username=f"extra-user-{suffix}-{uuid.uuid4().hex[:6]}",
        email=f"extra-{suffix}-{uuid.uuid4().hex[:6]}@example.test",
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


# ---------------------------------------------------------------------------
# Router: member visibility (notification center is not an admin surface)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_member_reads_notifications_but_not_channels(
    db_session, app_client, seed_project
):
    """A plain project member sees their notifications and unread count.

    The notification center used to be reachable only through the admin-only
    navigation group; the API already allowed members (analytics:view). This
    test pins that contract so a later permission edit cannot silently take
    the page away again. Channel administration stays admin-only.
    """
    member = await _make_user(db_session, "reader")
    db_session.add(ProjectMember(project_id=seed_project.id, user_id=member.id, role="member"))
    notification = Notification(
        project_id=seed_project.id,
        recipient_id=member.id,
        title="你被提及",
        message="成员可见的通知",
        status=NotificationStatus.sent.value,
    )
    db_session.add(notification)
    await db_session.flush()

    await _act_as(member)
    async with _make_client(app_client) as c:
        listed = await c.get(
            "/api/v1/notifications", params={"project_id": str(seed_project.id)}
        )
        unread = await c.get(
            "/api/v1/notifications/unread-count",
            params={"project_id": str(seed_project.id)},
        )
        channels = await c.get(
            "/api/v1/notifications/channels",
            params={"project_id": str(seed_project.id)},
        )
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()] == [str(notification.id)]
    assert unread.status_code == 200, unread.text
    assert unread.json()["count"] == 1
    # settings:view stays denied for members (channel administration).
    assert channels.status_code == 403


@pytest.mark.asyncio
async def test_non_member_cannot_read_project_notifications(
    db_session, app_client, seed_project
):
    outsider = await _make_user(db_session, "outsider-read")
    await _act_as(outsider)
    async with _make_client(app_client) as c:
        listed = await c.get(
            "/api/v1/notifications", params={"project_id": str(seed_project.id)}
        )
    assert listed.status_code == 403


# ---------------------------------------------------------------------------
# Router: update_channel
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_channel_not_found(db_session, app_client):
    async with _make_client(app_client) as c:
        r = await c.put(
            f"/api/v1/notifications/channels/{uuid.uuid4()}",
            json={"name": "whatever"},
        )
    assert r.status_code == 404
    assert r.json()["detail"] == "通知渠道不存在"


@pytest.mark.asyncio
async def test_update_channel_success(db_session, app_client, seed_project):
    async with _make_client(app_client) as c:
        created = await c.post(
            "/api/v1/notifications/channels",
            json={
                "project_id": str(seed_project.id),
                "name": "chan-before",
                "channel_type": "in_app",
            },
        )
        assert created.status_code == 201, created.text
        channel_id = created.json()["id"]

        r = await c.put(
            f"/api/v1/notifications/channels/{channel_id}",
            json={"name": "chan-after", "is_active": False},
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["name"] == "chan-after"
    assert body["is_active"] is False


# ---------------------------------------------------------------------------
# Router: send_notification recipient / channel validation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_notification_recipient_not_member_rejected(
    db_session, app_client, seed_project
):
    outsider = await _make_user(db_session, "outsider")
    async with _make_client(app_client) as c:
        r = await c.post(
            "/api/v1/notifications/",
            json={
                "project_id": str(seed_project.id),
                "title": "t",
                "message": "m",
                "recipient_id": str(outsider.id),
            },
        )
    assert r.status_code == 400
    assert r.json()["detail"] == "通知接收者不是项目成员"


@pytest.mark.asyncio
async def test_send_notification_recipient_project_member_ok(
    db_session, app_client, seed_project
):
    member = await _make_user(db_session, "member")
    db_session.add(ProjectMember(project_id=seed_project.id, user_id=member.id))
    await db_session.flush()

    async with _make_client(app_client) as c:
        r = await c.post(
            "/api/v1/notifications/",
            json={
                "project_id": str(seed_project.id),
                "title": "hello member",
                "message": "m",
                "recipient_id": str(member.id),
            },
        )
    assert r.status_code == 201, r.text
    assert r.json()["recipient_id"] == str(member.id)
    assert r.json()["status"] == "sent"  # in_app delivery without channel


@pytest.mark.asyncio
async def test_send_notification_recipient_is_project_owner_ok(
    db_session, app_client, seed_user, seed_project
):
    # Second project owned by `owner`; seed_user is promoted to system admin
    # (treated as owner role for permission checks) so it passes the
    # settings/administer gate, while the recipient qualifies purely via
    # Project.owner_id (no ProjectMember row).
    from app.models.user import UserRole

    owner = await _make_user(db_session, "owner")
    project2 = Project(
        name="Owner Project",
        key=f"P{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db_session.add(project2)
    await db_session.flush()
    seed_user.role = UserRole.admin.value

    async with _make_client(app_client) as c:
        r = await c.post(
            "/api/v1/notifications/",
            json={
                "project_id": str(project2.id),
                "title": "hello owner",
                "message": "m",
                "recipient_id": str(owner.id),
            },
        )
    assert r.status_code == 201, r.text
    assert r.json()["recipient_id"] == str(owner.id)


@pytest.mark.asyncio
async def test_send_notification_channel_from_other_project_rejected(
    db_session, app_client, seed_user, seed_project
):
    other_project = Project(
        name="Other Project",
        key=f"P{uuid.uuid4().hex[:6].upper()}",
        owner_id=seed_user.id,
    )
    db_session.add(other_project)
    await db_session.flush()
    foreign_channel = NotificationChannel(
        project_id=other_project.id,
        name="foreign",
        channel_type=NotificationChannelType.in_app.value,
    )
    db_session.add(foreign_channel)
    await db_session.flush()

    async with _make_client(app_client) as c:
        r_missing = await c.post(
            "/api/v1/notifications/",
            json={
                "project_id": str(seed_project.id),
                "title": "t",
                "message": "m",
                "channel_id": str(uuid.uuid4()),
            },
        )
        r_foreign = await c.post(
            "/api/v1/notifications/",
            json={
                "project_id": str(seed_project.id),
                "title": "t",
                "message": "m",
                "channel_id": str(foreign_channel.id),
            },
        )
    assert r_missing.status_code == 400
    assert r_foreign.status_code == 400
    assert r_foreign.json()["detail"] == "通知渠道不属于当前项目"


@pytest.mark.asyncio
async def test_send_notification_with_valid_channel(db_session, app_client, seed_project):
    channel = NotificationChannel(
        project_id=seed_project.id,
        name="in-app-chan",
        channel_type=NotificationChannelType.in_app.value,
    )
    db_session.add(channel)
    await db_session.flush()
    await db_session.refresh(channel)

    async with _make_client(app_client) as c:
        r = await c.post(
            "/api/v1/notifications/",
            json={
                "project_id": str(seed_project.id),
                "title": "channeled",
                "message": "m",
                "channel_id": str(channel.id),
            },
        )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["channel_id"] == str(channel.id)
    assert body["status"] == "sent"


# ---------------------------------------------------------------------------
# Service: delivery branches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_deliver_without_any_channel_marks_sent(db_session, seed_project):
    notification = await create_notification(
        db_session, seed_project.id, "no channel", "body"
    )
    assert notification.status == NotificationStatus.sent.value
    assert notification.provider_response == "delivered in-app without explicit channel"
    assert notification.sent_at is not None


@pytest.mark.asyncio
async def test_deliver_via_inactive_channel_marks_failed(db_session, seed_project):
    channel = NotificationChannel(
        project_id=seed_project.id,
        name="inactive",
        channel_type=NotificationChannelType.in_app.value,
        is_active=False,
    )
    db_session.add(channel)
    await db_session.flush()
    await db_session.refresh(channel)

    notification = await create_notification(
        db_session, seed_project.id, "t", "m", channel_id=channel.id
    )
    assert notification.status == NotificationStatus.failed.value
    assert "channel inactive" in notification.provider_response


@pytest.mark.asyncio
async def test_deliver_via_email_channel_marks_failed(db_session, seed_project):
    channel = NotificationChannel(
        project_id=seed_project.id,
        name="mail",
        channel_type=NotificationChannelType.email.value,
        target="smtp://mail.example.test",
    )
    db_session.add(channel)
    await db_session.flush()
    await db_session.refresh(channel)

    notification = await create_notification(
        db_session, seed_project.id, "t", "m", channel_id=channel.id
    )
    assert notification.status == NotificationStatus.failed.value
    assert "external mail provider" in notification.provider_response


@pytest.mark.asyncio
async def test_deliver_unsupported_channel_type_marks_failed(db_session, seed_project):
    # Persist a valid channel, then mutate its type in-memory only (never
    # flushed) so deliver_notification's db.get hits the identity map.
    channel = NotificationChannel(
        project_id=seed_project.id,
        name="weird",
        channel_type=NotificationChannelType.in_app.value,
    )
    db_session.add(channel)
    await db_session.flush()
    channel.channel_type = "carrier-pigeon"

    notification = Notification(
        project_id=seed_project.id,
        channel_id=channel.id,
        title="t",
        message="m",
    )
    db_session.add(notification)
    await deliver_notification(db_session, notification)
    assert notification.status == NotificationStatus.failed.value
    assert "unsupported channel type" in notification.provider_response


@pytest.mark.asyncio
async def test_deliver_http_channel_without_target_marks_failed(
    db_session, seed_project
):
    channel = NotificationChannel(
        project_id=seed_project.id,
        name="no-target",
        channel_type=NotificationChannelType.in_app.value,
    )
    db_session.add(channel)
    await db_session.flush()
    # In-memory mutation only: webhook type but no target.
    channel.channel_type = NotificationChannelType.webhook.value
    channel.target = None

    notification = Notification(
        project_id=seed_project.id,
        channel_id=channel.id,
        title="t",
        message="m",
    )
    db_session.add(notification)
    await deliver_notification(db_session, notification)
    assert notification.status == NotificationStatus.failed.value
    assert "target is required" in notification.provider_response


def test_build_http_payload_slack_format():
    channel = NotificationChannel(
        project_id=uuid.uuid4(),
        name="slack-chan",
        channel_type=NotificationChannelType.slack.value,
        target="https://hooks.slack.test/x",
    )
    notification = Notification(
        project_id=uuid.uuid4(),
        title="Deploy done",
        message="All green",
    )
    payload = _build_http_payload(notification, channel)
    assert payload["text"] == "*Deploy done*\nAll green"
    assert payload["metadata"]["event_type"] == "rdtools_notification"
    event_payload = payload["metadata"]["event_payload"]
    assert event_payload["title"] == "Deploy done"
    assert event_payload["recipient_id"] is None
    assert event_payload["created_at"] is None
