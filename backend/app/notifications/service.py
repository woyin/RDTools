"""Notification delivery service."""

import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.observability.logging import get_logger
from app.core.outbound_http import validate_outbound_url

logger = get_logger("app.notifications.service")

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import (
    Notification,
    NotificationChannel,
    NotificationChannelType,
    NotificationStatus,
)

HTTP_DELIVERY_TIMEOUT_SECONDS = 5.0


async def create_notification(
    db: AsyncSession,
    project_id: uuid.UUID,
    title: str,
    message: str,
    recipient_id: uuid.UUID | None = None,
    channel_id: uuid.UUID | None = None,
    *,
    related_entity_type: str | None = None,
    related_entity_id: uuid.UUID | None = None,
    mention_context: str | None = None,
) -> Notification:
    notification = Notification(
        project_id=project_id,
        channel_id=channel_id,
        recipient_id=recipient_id,
        title=title,
        message=message,
        related_entity_type=related_entity_type,
        related_entity_id=related_entity_id,
        mention_context=mention_context,
    )
    db.add(notification)
    await db.flush()
    await deliver_notification(db, notification)
    await db.flush()
    return notification


async def deliver_notification(db: AsyncSession, notification: Notification) -> None:
    channel = None
    if notification.channel_id:
        channel = await db.get(NotificationChannel, notification.channel_id)
    elif notification.project_id:
        result = await db.execute(
            select(NotificationChannel).where(
                NotificationChannel.project_id == notification.project_id,
                NotificationChannel.channel_type == NotificationChannelType.in_app.value,
                NotificationChannel.is_active.is_(True),
            )
        )
        channel = result.scalars().first()

    if not channel:
        _mark_sent(notification, "delivered in-app without explicit channel")
        return

    notification.channel_id = channel.id
    if not channel.is_active:
        _mark_failed(notification, f"channel inactive: {channel.name}")
        return

    if channel.channel_type == NotificationChannelType.in_app.value:
        _mark_sent(notification, f"delivered via in_app:{channel.name}")
        return

    if channel.channel_type in {
        NotificationChannelType.webhook.value,
        NotificationChannelType.slack.value,
    }:
        await _deliver_http_notification(notification, channel)
        return

    if channel.channel_type == NotificationChannelType.email.value:
        _mark_failed(notification, "email delivery requires an external mail provider")
    else:
        _mark_failed(notification, f"unsupported channel type: {channel.channel_type}")


async def _deliver_http_notification(
    notification: Notification,
    channel: NotificationChannel,
) -> None:
    if not channel.target:
        _mark_failed(notification, f"{channel.channel_type} channel target is required")
        return

    payload = _build_http_payload(notification, channel)
    try:
        await validate_outbound_url(channel.target)
        async with httpx.AsyncClient(
            timeout=HTTP_DELIVERY_TIMEOUT_SECONDS, follow_redirects=False
        ) as client:
            response = await client.post(channel.target, json=payload)
            response.raise_for_status()
    except (httpx.HTTPError, ValueError) as exc:
        _mark_failed(notification, f"{channel.channel_type} delivery failed: {exc}")
        return

    _mark_sent(notification, f"delivered via {channel.channel_type}:{channel.name} HTTP {response.status_code}")


def _build_http_payload(
    notification: Notification,
    channel: NotificationChannel,
) -> dict[str, Any]:
    base_payload: dict[str, Any] = {
        "notification_id": str(notification.id),
        "project_id": str(notification.project_id),
        "recipient_id": str(notification.recipient_id) if notification.recipient_id else None,
        "title": notification.title,
        "message": notification.message,
        "created_at": notification.created_at.isoformat() if notification.created_at else None,
    }
    if channel.channel_type == NotificationChannelType.slack.value:
        return {
            "text": f"*{notification.title}*\n{notification.message}",
            "metadata": {
                "event_type": "rdtools_notification",
                "event_payload": base_payload,
            },
        }
    return base_payload


def _mark_sent(notification: Notification, provider_response: str) -> None:
    notification.status = NotificationStatus.sent.value
    # sent_at is a naive column (models/notification.py): store naive UTC,
    # the same way other naive DateTime writers in this repo do.
    notification.sent_at = datetime.now(UTC).replace(tzinfo=None)
    notification.provider_response = provider_response
    logger.info(
        "Notification %s sent: %s",
        notification.id,
        provider_response,
        extra={
            "notification_id": str(notification.id),
            "project_id": str(notification.project_id),
            "delivery_result": "sent",
        },
    )


def _mark_failed(notification: Notification, provider_response: str) -> None:
    notification.status = NotificationStatus.failed.value
    notification.sent_at = None
    notification.provider_response = provider_response
    logger.warning(
        "Notification %s failed: %s",
        notification.id,
        provider_response,
        extra={
            "notification_id": str(notification.id),
            "project_id": str(notification.project_id),
            "delivery_result": "failed",
        },
    )
