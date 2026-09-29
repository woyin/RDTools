"""Notification delivery and automation integration tests."""

import json
import uuid
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401 - register model metadata
from app.automations.service import trigger_automations
from app.core.database import Base
from app.core.database import get_db
from app.core.deps import get_current_user
from app.main import app
from app.models.automation import AutomationAction, AutomationRule, AutomationTrigger
from app.models.legacy_id_map import LegacyIdMap
from app.models.notification import (
    Notification,
    NotificationChannel,
    NotificationChannelType,
    NotificationStatus,
)
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem
from app.notifications import service as notification_service
from app.notifications.service import create_notification


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as session:
        yield session
    await engine.dispose()


async def _seed_project(db: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    user_id = uuid.uuid4()
    project_id = uuid.uuid4()
    db.add_all(
        [
            User(
                id=user_id,
                username=f"user-{user_id}",
                email=f"{user_id}@example.test",
            ),
            Project(
                id=project_id,
                name="Platform",
                key=f"P{str(project_id)[:7]}",
                owner_id=user_id,
            ),
        ]
    )
    await db.flush()
    return user_id, project_id


@pytest.mark.asyncio
async def test_webhook_notification_posts_payload_and_marks_sent(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    class FakeResponse:
        status_code = 202

        def raise_for_status(self) -> None:
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        async def post(self, url, json):
            calls.append({"url": url, "json": json, "timeout": self.kwargs["timeout"]})
            return FakeResponse()

    monkeypatch.setattr(notification_service.httpx, "AsyncClient", FakeAsyncClient)
    async def allow_test_url(url):
        return None
    monkeypatch.setattr(notification_service, "validate_outbound_url", allow_test_url)

    user_id, project_id = await _seed_project(db_session)
    channel = NotificationChannel(
        project_id=project_id,
        name="Release webhook",
        channel_type=NotificationChannelType.webhook.value,
        target="https://hooks.example.test/rdtools",
    )
    db_session.add(channel)
    await db_session.flush()

    notification = await create_notification(
        db_session,
        project_id,
        "Release ready",
        "Version 1.2.3 is ready for approval.",
        recipient_id=user_id,
        channel_id=channel.id,
    )

    assert notification.status == NotificationStatus.sent.value
    assert notification.sent_at is not None
    assert notification.provider_response == "delivered via webhook:Release webhook HTTP 202"
    assert calls == [
        {
            "url": "https://hooks.example.test/rdtools",
            "json": {
                "notification_id": str(notification.id),
                "project_id": str(project_id),
                "recipient_id": str(user_id),
                "title": "Release ready",
                "message": "Version 1.2.3 is ready for approval.",
                "created_at": notification.created_at.isoformat(),
            },
            "timeout": notification_service.HTTP_DELIVERY_TIMEOUT_SECONDS,
        }
    ]


@pytest.mark.asyncio
async def test_notify_owner_automation_creates_notification_record(
    db_session: AsyncSession,
) -> None:
    user_id, project_id = await _seed_project(db_session)
    channel = NotificationChannel(
        project_id=project_id,
        name="Product inbox",
        channel_type=NotificationChannelType.in_app.value,
    )
    rule = AutomationRule(
        project_id=project_id,
        name="Notify on failed test",
        trigger=AutomationTrigger.test_failed.value,
        action=AutomationAction.notify_owner.value,
    )
    db_session.add_all([channel, rule])
    await db_session.flush()

    runs = await trigger_automations(
        db_session,
        project_id,
        AutomationTrigger.test_failed.value,
        "test_run_result:case-1:failed",
        actor_id=user_id,
    )

    notifications = (
        await db_session.execute(select(Notification).where(Notification.project_id == project_id))
    ).scalars().all()

    assert len(runs) == 1
    assert runs[0].status == "success"
    assert runs[0].result == "已创建通知记录"
    assert len(notifications) == 1
    assert notifications[0].channel_id == channel.id
    assert notifications[0].recipient_id == user_id
    assert notifications[0].status == NotificationStatus.sent.value


@pytest.mark.asyncio
async def test_webhook_channel_requires_delivery_target(
    db_session: AsyncSession,
) -> None:
    _, project_id = await _seed_project(db_session)
    db_session.add(
        NotificationChannel(
            project_id=project_id,
            name="Broken webhook",
            channel_type=NotificationChannelType.webhook.value,
        )
    )

    with pytest.raises(IntegrityError):
        await db_session.flush()


@pytest.mark.asyncio
async def test_update_status_automation_mutates_configured_entity(
    db_session: AsyncSession,
) -> None:
    user_id, project_id = await _seed_project(db_session)
    item = WorkItem(
        project_id=project_id,
        type="bug",
        title="Broken checkout",
        status="needs_triage",
        reporter_id=user_id,
    )
    db_session.add(item)
    await db_session.flush()
    # JR-M06: legacy issue rules resolve through legacy_id_map and their
    # status values map onto the M05 vocabulary.
    legacy_issue_id = uuid.uuid4()
    db_session.add(
        LegacyIdMap(
            entity_type="issue",
            legacy_id=legacy_issue_id,
            work_item_id=item.id,
        )
    )
    await db_session.flush()
    rule = AutomationRule(
        project_id=project_id,
        name="Start urgent work",
        trigger=AutomationTrigger.manual.value,
        action=AutomationAction.update_status.value,
        action_config=json.dumps(
            {
                "entity_type": "issue",
                "entity_id": str(legacy_issue_id),
                "status": "in_progress",
            }
        ),
    )
    db_session.add(rule)
    await db_session.flush()

    runs = await trigger_automations(
        db_session,
        project_id,
        AutomationTrigger.manual.value,
        "manual:start",
        actor_id=user_id,
    )

    assert len(runs) == 1
    assert runs[0].status == "success"
    assert runs[0].result == "已更新 work_item 状态：needs_triage->in_progress"
    await db_session.refresh(item)
    assert item.status == "in_progress"


@pytest.mark.asyncio
async def test_notification_api_creates_in_app_notification(
    db_session: AsyncSession,
) -> None:
    user_id, project_id = await _seed_project(db_session)
    current_user = await db_session.get(User, user_id)
    db_session.add(
        NotificationChannel(
            project_id=project_id,
            name="Default inbox",
            channel_type=NotificationChannelType.in_app.value,
        )
    )
    await db_session.flush()

    async def override_db():
        yield db_session

    async def override_user():
        return current_user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.post(
                "/api/v1/notifications/",
                json={
                    "project_id": str(project_id),
                    "recipient_id": str(user_id),
                    "title": "API notification",
                    "message": "Created through FastAPI routing.",
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    body = response.json()
    assert body["project_id"] == str(project_id)
    assert body["recipient_id"] == str(user_id)
    assert body["title"] == "API notification"
    assert body["status"] == NotificationStatus.sent.value
