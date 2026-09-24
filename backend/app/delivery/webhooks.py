"""Webhook delivery verification and deduplication service (P12)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.delivery_webhook_event import DeliveryWebhookEvent
from app.models.integration import Integration


def extract_delivery_id(request: Request, payload: dict[str, Any]) -> str | None:
    """Extract standard unique delivery ID from headers or payload."""
    headers = request.headers
    # GitHub: X-GitHub-Delivery
    # GitLab: X-Gitlab-Event-UUID
    # Generic: X-Delivery-Id
    return (
        headers.get("x-github-delivery")
        or headers.get("x-gitlab-event-uuid")
        or headers.get("x-delivery-id")
        or headers.get("x-request-id")
        or payload.get("delivery_id")
        or payload.get("event_id")
    )


def extract_event_type(request: Request, payload: dict[str, Any]) -> str:
    headers = request.headers
    return (
        headers.get("x-github-event")
        or headers.get("x-gitlab-event")
        or payload.get("object_kind")
        or payload.get("event_type")
        or "unknown"
    )


async def deduplicate_and_record_delivery(
    db: AsyncSession,
    integration: Integration,
    delivery_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> tuple[bool, DeliveryWebhookEvent | None]:
    """Check if delivery was already processed; if so return (True, event).

    If new, record it and return (False, new_event).
    """
    stmt = select(DeliveryWebhookEvent).where(
        DeliveryWebhookEvent.integration_id == integration.id,
        DeliveryWebhookEvent.delivery_id == delivery_id,
    )
    existing = (await db.execute(stmt)).scalar_one_or_none()
    if existing is not None:
        return True, existing

    payload_str = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    payload_hash = hashlib.sha256(payload_str.encode("utf-8")).hexdigest()

    event = DeliveryWebhookEvent(
        integration_id=integration.id,
        provider=integration.integration_type,
        delivery_id=delivery_id,
        event_type=event_type,
        payload_hash=payload_hash,
        status="processed",
    )
    db.add(event)
    await db.flush()
    return False, event
