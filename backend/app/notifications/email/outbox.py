"""Durable email outbox enqueue/claim logic (JR-U09).

enqueue happens inside the request transaction (durable outbox pattern);
sending happens only in the outbox worker — never on the request path.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import EmailConfig, get_settings
from app.core.observability.logging import get_logger
from app.models.email_outbox import EmailOutbox, EmailOutboxStatus
from app.models.notification import Notification
from app.models.user import User
from app.notifications.email.templates import (
    render_email_html,
    render_email_subject,
    render_email_text,
)

logger = get_logger("app.notifications.email")


def email_config(settings=None) -> EmailConfig:
    return (settings or get_settings()).email


def is_email_configured(settings=None) -> bool:
    config = email_config(settings)
    return bool(config.smtp_host.strip() and config.smtp_from.strip())


async def enqueue_email(
    db: AsyncSession,
    notification: Notification,
    recipient_id: uuid.UUID,
    *,
    prefix: str,
    link: str | None = None,
    settings=None,
) -> EmailOutbox | None:
    """Queue a notification email in the same transaction as the notification.

    Returns None (and enqueues nothing) when SMTP is unconfigured, when the
    recipient has no usable address, or when the recipient already exists in
    the outbox for this notification.
    """
    if not is_email_configured(settings):
        return None
    config = email_config(settings)
    user = await db.get(User, recipient_id)
    if user is None or not (user.email or "").strip():
        return None
    duplicate = await db.scalar(
        select(EmailOutbox.id).where(
            EmailOutbox.notification_id == notification.id,
            EmailOutbox.recipient == user.email,
        )
    )
    if duplicate is not None:
        return None

    base_url = config.app_base_url
    subject = render_email_subject(prefix, notification.title)
    common = {
        "prefix": prefix,
        "title": notification.title,
        "message": notification.message,
        "link": link,
        "base_url": base_url,
    }
    row = EmailOutbox(
        notification_id=notification.id,
        recipient=user.email,
        subject=subject,
        body_html=render_email_html(**common),
        body_text=render_email_text(**common),
        status=EmailOutboxStatus.pending.value,
        attempts=0,
        next_attempt_at=datetime.now(UTC),
    )
    db.add(row)
    await db.flush()
    return row


async def due_outbox_rows(db: AsyncSession, *, now: datetime, limit: int = 50) -> list[EmailOutbox]:
    """Claim due pending rows (attempts reset handled by the worker)."""
    result = await db.execute(
        select(EmailOutbox)
        .where(
            EmailOutbox.status == EmailOutboxStatus.pending.value,
            EmailOutbox.next_attempt_at.is_not(None),
            EmailOutbox.next_attempt_at <= now,
        )
        .order_by(EmailOutbox.next_attempt_at, EmailOutbox.id)
        .limit(limit)
    )
    return list(result.scalars().all())


async def latest_outbox_for(db: AsyncSession, notification_id: uuid.UUID) -> EmailOutbox | None:
    return await db.scalar(
        select(EmailOutbox)
        .where(EmailOutbox.notification_id == notification_id)
        .order_by(EmailOutbox.created_at.desc(), EmailOutbox.id.desc())
        .limit(1)
    )
