"""Outbound webhook delivery service with HMAC signing and retry."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outbound_webhook import OutboundWebhook, WebhookDeliveryLog
from app.outbound_webhooks.security import validate_webhook_url

from app.core.observability.logging import get_logger

logger = get_logger("app.outbound_webhooks")

_MAX_ATTEMPTS = 3
_RETRY_DELAY_SECONDS = 1
_TIMEOUT_SECONDS = 15


class OutboundWebhookService:
    @staticmethod
    def compute_hmac_signature(secret: str, payload: bytes | str) -> str:
        """Compute HMAC-SHA256 signature for payload."""
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        return hmac.new(
            secret.encode("utf-8"), payload, hashlib.sha256
        ).hexdigest()

    @staticmethod
    def verify_hmac_signature(
        secret: str, payload: bytes | str, signature: str
    ) -> bool:
        """Verify HMAC-SHA256 signature."""
        expected = OutboundWebhookService.compute_hmac_signature(secret, payload)
        return hmac.compare_digest(expected, signature)

    @staticmethod
    async def deliver_webhook(
        db: AsyncSession,
        webhook: OutboundWebhook,
        event_type: str,
        payload: dict,
    ) -> WebhookDeliveryLog:
        """Deliver a webhook with retry logic (max 3 attempts)."""
        await validate_webhook_url(webhook.url)
        payload_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        headers = {"Content-Type": "application/json"}
        if webhook.headers:
            try:
                extra = json.loads(webhook.headers)
                headers.update(extra)
            except (json.JSONDecodeError, TypeError):
                pass

        if webhook.secret:
            sig = OutboundWebhookService.compute_hmac_signature(
                webhook.secret, payload_bytes
            )
            headers["X-Webhook-Signature"] = sig

        status_code = None
        response_body = None
        success = False
        attempts = 0

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS, follow_redirects=False) as client:
            for attempt in range(1, _MAX_ATTEMPTS + 1):
                attempts = attempt
                try:
                    resp = await client.post(
                        webhook.url, content=payload_bytes, headers=headers
                    )
                    status_code = resp.status_code
                    response_body = resp.text[:5000]
                    success = 200 <= status_code < 300
                    if success:
                        break
                except (httpx.HTTPError, Exception) as exc:
                    response_body = str(exc)[:5000]
                    logger.warning(
                        "Webhook delivery attempt %d/%d failed: %s",
                        attempt,
                        _MAX_ATTEMPTS,
                        exc,
                    )

        log = WebhookDeliveryLog(
            webhook_id=webhook.id,
            event_type=event_type,
            payload=payload_bytes.decode("utf-8"),
            status_code=status_code,
            response_body=response_body,
            success=success,
            attempts=attempts,
            delivered_at=datetime.now(UTC) if success else None,
        )
        db.add(log)
        await db.flush()
        await db.refresh(log)
        return log

    @staticmethod
    async def deliver_to_project_webhooks(
        db: AsyncSession,
        project_id,
        event_type: str,
        payload: dict,
    ) -> list[WebhookDeliveryLog]:
        """Deliver an event to all enabled webhooks for a project."""
        result = await db.execute(
            select(OutboundWebhook).where(
                OutboundWebhook.project_id == project_id,
                OutboundWebhook.enabled.is_(True),
            )
        )
        webhooks = result.scalars().all()

        logs: list[WebhookDeliveryLog] = []
        for webhook in webhooks:
            # Check if webhook subscribes to this event type
            if webhook.events:
                try:
                    subscribed = json.loads(webhook.events)
                    if isinstance(subscribed, list) and event_type not in subscribed:
                        continue
                except (json.JSONDecodeError, TypeError):
                    pass
            log = await OutboundWebhookService.deliver_webhook(
                db, webhook, event_type, payload
            )
            logs.append(log)
        return logs
