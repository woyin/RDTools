"""SSRF and integration secret-boundary regression tests."""

import uuid

import httpx
import pytest

from app.core.deps import get_current_user
from app.im_integration.schemas import IMNotification
from app.im_integration.service import IMIntegrationService
from app.integrations.service import IntegrationService
from app.models.integration import IntegrationType
from app.models.notification import Notification, NotificationChannel, NotificationChannelType
from app.notifications.service import deliver_notification
from app.models.user import User


@pytest.mark.asyncio
async def test_notification_delivery_rejects_private_target(db_session, seed_project):
    channel = NotificationChannel(
        project_id=seed_project.id,
        name="Private target",
        channel_type=NotificationChannelType.webhook.value,
        target="http://127.0.0.1/internal",
    )
    db_session.add(channel)
    await db_session.flush()
    notification = Notification(
        project_id=seed_project.id,
        channel_id=channel.id,
        title="Blocked",
        message="Must not reach localhost",
    )
    db_session.add(notification)
    await db_session.flush()
    await deliver_notification(db_session, notification)
    assert notification.status == "failed"
    assert "私有网络" in notification.provider_response


@pytest.mark.asyncio
async def test_im_delivery_rejects_private_target():
    sent = await IMIntegrationService.send_im_notification(
        IntegrationType.slack.value,
        {"webhook_url": "http://127.0.0.1/internal"},
        IMNotification(title="Blocked", message="blocked"),
    )
    assert sent is False


@pytest.mark.asyncio
async def test_integration_connection_rejects_private_target():
    result = await IntegrationService.test_connection(
        IntegrationType.jenkins,
        {"url": "http://127.0.0.1", "username": "x", "token": "y"},
    )
    assert result["success"] is False
    assert "私有网络" in result["message"]


@pytest.mark.asyncio
async def test_non_member_cannot_list_integrations(db_session, app_client, seed_project):
    outsider = User(
        username=f"outsider-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@test.invalid",
    )
    db_session.add(outsider)
    await db_session.flush()
    app_client.dependency_overrides[get_current_user] = lambda: outsider
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as client:
        response = await client.get(
            "/api/v1/integrations/", params={"project_id": str(seed_project.id)}
        )
    assert response.status_code == 403
