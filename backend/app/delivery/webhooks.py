"""Durable intake and recoverable processing for inbound integration events."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import Request
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.delivery_webhook_event import DeliveryWebhookEvent
from app.models.integration import Integration
from app.core.observability.logging import get_logger

logger = get_logger("app.delivery.webhooks")

MAX_WEBHOOK_PAYLOAD_BYTES = 1_048_576
MAX_DELIVERY_ATTEMPTS = 5
WEBHOOK_LEASE_SECONDS = 600
WEBHOOK_PAYLOAD_RETENTION_DAYS = 30
WEBHOOK_RETRY_BASE_SECONDS = 30


class DeliveryConflictError(ValueError):
    """A delivery ID was reused with different content."""


def _integration_config(integration: Integration) -> dict[str, Any]:
    try:
        config = json.loads(integration.config or "{}")
    except json.JSONDecodeError, TypeError:
        raise ValueError("integration_config_invalid") from None
    if not isinstance(config, dict):
        raise ValueError("integration_config_invalid")
    return config


def verify_webhook_signature(integration: Integration, raw_body: bytes, headers) -> bool:
    """Validate provider signatures when an integration has a signing secret."""
    config = _integration_config(integration)
    secret = config.get("webhook_secret")
    if not secret:
        return True  # Existing high-entropy webhook URL tokens remain supported.
    if not isinstance(secret, str):
        return False
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    if integration.integration_type == "github":
        supplied = headers.get("x-hub-signature-256", "")
        expected = f"sha256={digest}"
    elif integration.integration_type == "gitlab":
        supplied = headers.get("x-gitlab-token", "")
        expected = secret
    else:
        supplied = headers.get("x-webhook-signature", "")
        expected = f"sha256={digest}"
    return bool(supplied) and hmac.compare_digest(supplied, expected)


def _normalized_repository(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    result = value.strip()
    if result.startswith("git@") and ":" in result:
        result = result.split(":", 1)[1]
    elif "://" in result:
        result = urlsplit(result).path
    result = result.split("?", 1)[0].split("#", 1)[0].strip("/").lower()
    if result.endswith(".git"):
        result = result[:-4]
    return result or None


def repository_matches(integration: Integration, payload: dict[str, Any]) -> bool:
    """Enforce the configured repository binding before storing an inbox item."""
    config = _integration_config(integration)
    configured = config.get("repo_url") or config.get("repository")
    if isinstance(configured, dict):
        configured = configured.get("full_name") or configured.get("url")
    expected = _normalized_repository(configured)
    if expected is None:
        return True

    candidates: list[Any] = []
    for key in ("repository", "project"):
        value = payload.get(key)
        if isinstance(value, dict):
            candidates.extend(
                value.get(name)
                for name in (
                    "full_name",
                    "path_with_namespace",
                    "name_with_owner",
                    "url",
                    "html_url",
                    "clone_url",
                    "git_http_url",
                )
            )
    build = payload.get("build")
    if isinstance(build, dict) and isinstance(build.get("scm"), dict):
        candidates.append(build["scm"].get("url"))
    return any(_normalized_repository(candidate) == expected for candidate in candidates)


def extract_delivery_id(request: Request, payload: dict[str, Any]) -> str | None:
    """Extract standard provider delivery IDs, preferring stable provider IDs."""
    headers = request.headers
    return (
        headers.get("x-github-delivery")
        or headers.get("x-gitlab-event-uuid")
        or headers.get("x-delivery-id")
        or payload.get("delivery_id")
        or payload.get("event_id")
        or headers.get("x-request-id")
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


def _canonical_payload(payload: dict[str, Any]) -> tuple[str, str]:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    payload_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def redact(value: Any) -> Any:
        if isinstance(value, dict):
            safe = {}
            for key, nested in value.items():
                normalized = str(key).lower().replace("-", "_")
                if any(
                    marker in normalized
                    for marker in (
                        "authorization",
                        "token",
                        "secret",
                        "password",
                        "api_key",
                        "private_key",
                    )
                ):
                    safe[key] = "[REDACTED]"
                else:
                    safe[key] = redact(nested)
            return safe
        if isinstance(value, list):
            return [redact(item) for item in value]
        return value

    safe_encoded = json.dumps(
        redact(payload),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return safe_encoded, payload_hash


def _legacy_payload_hash(payload: dict[str, Any]) -> str:
    """Hash format used by the previous receipt-only webhook implementation."""
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


async def receive_delivery(
    db: AsyncSession,
    integration: Integration,
    delivery_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> tuple[bool, DeliveryWebhookEvent]:
    """Persist a verified receipt, deduplicating concurrent retries by content."""
    if not delivery_id or len(delivery_id) > 255:
        raise ValueError("delivery_id_required")
    payload_json, payload_hash = _canonical_payload(payload)
    legacy_hash = _legacy_payload_hash(payload)
    statement = select(DeliveryWebhookEvent).where(
        DeliveryWebhookEvent.integration_id == integration.id,
        DeliveryWebhookEvent.delivery_id == delivery_id,
    )
    existing = await db.scalar(statement)
    if existing is not None:
        legacy_match = (
            existing.payload is None
            and existing.status == "processed"
            and existing.payload_hash == legacy_hash
        )
        if existing.payload_hash != payload_hash and not legacy_match:
            raise DeliveryConflictError("delivery_id_content_mismatch")
        return True, existing

    event = DeliveryWebhookEvent(
        integration_id=integration.id,
        provider=integration.integration_type,
        delivery_id=delivery_id,
        event_type=event_type[:100],
        payload_hash=payload_hash,
        payload=payload_json,
        status="received",
    )
    try:
        # The savepoint lets a losing concurrent insert inspect the winning
        # receipt without poisoning the request's outer transaction.
        async with db.begin_nested():
            db.add(event)
            await db.flush()
    except IntegrityError:
        existing = await db.scalar(statement.execution_options(populate_existing=True))
        if existing is None:
            raise
        legacy_match = (
            existing.payload is None
            and existing.status == "processed"
            and existing.payload_hash == legacy_hash
        )
        if existing.payload_hash != payload_hash and not legacy_match:
            raise DeliveryConflictError("delivery_id_content_mismatch") from None
        return True, existing
    return False, event


def _postgres_for_update(db: AsyncSession):
    return getattr(db.get_bind().dialect, "name", "") == "postgresql"


async def _claim_delivery(session_factory, worker_id: str):
    from app.execution.jobs import database_now

    async with session_factory() as db:
        now = await database_now(db)
        statement = (
            select(DeliveryWebhookEvent)
            .where(
                or_(
                    (DeliveryWebhookEvent.status.in_(["received", "retryable"]))
                    & (DeliveryWebhookEvent.available_at <= now),
                    (DeliveryWebhookEvent.status == "processing")
                    & (DeliveryWebhookEvent.lease_expires_at <= now),
                )
            )
            .order_by(DeliveryWebhookEvent.available_at, DeliveryWebhookEvent.id)
            .limit(1)
        )
        if _postgres_for_update(db):
            statement = statement.with_for_update(skip_locked=True)
        event = await db.scalar(statement)
        if event is None:
            return None
        token = uuid.uuid4()
        event.status = "processing"
        event.attempt_count += 1
        event.lease_owner = worker_id[:120]
        event.lease_token = token
        event.lease_expires_at = now + timedelta(seconds=WEBHOOK_LEASE_SECONDS)
        event.error_detail = None
        event_id = event.id
        attempt = event.attempt_count
        await db.commit()
        return event_id, token, attempt


async def _dispatch_delivery(
    db: AsyncSession,
    integration: Integration,
    payload: dict[str, Any],
    *,
    event_type: str,
    delivery_id: str,
):
    """Reuse the existing provider handlers after the durable receipt commits."""
    from app.integrations.service import IntegrationService

    await IntegrationService.process_webhook_delivery(
        db,
        integration,
        payload,
        event_type=event_type,
        delivery_id=delivery_id,
    )


async def _record_delivery_failure(
    session_factory, event_id, token, attempt: int, exc: Exception
) -> None:
    from app.execution.jobs import database_now

    async with session_factory() as db:
        event = await db.get(DeliveryWebhookEvent, event_id, populate_existing=True)
        if event is None or event.lease_token != token or event.status != "processing":
            return
        now = await database_now(db)
        event.status = "dead_letter" if attempt >= MAX_DELIVERY_ATTEMPTS else "retryable"
        event.error_detail = type(exc).__name__[:100]
        if event.status == "retryable":
            delay = min(WEBHOOK_RETRY_BASE_SECONDS * (2 ** (attempt - 1)), 300)
            event.available_at = now + timedelta(seconds=delay)
        else:
            event.payload_expires_at = now + timedelta(days=WEBHOOK_PAYLOAD_RETENTION_DAYS)
        event.lease_owner = None
        event.lease_token = None
        event.lease_expires_at = None
        await db.commit()


async def _assert_delivery_lease(db: AsyncSession, event_id, token) -> datetime:
    from app.execution.jobs import database_now

    now = await database_now(db)
    current = await db.scalar(
        select(DeliveryWebhookEvent.id)
        .where(
            DeliveryWebhookEvent.id == event_id,
            DeliveryWebhookEvent.lease_token == token,
            DeliveryWebhookEvent.status == "processing",
            DeliveryWebhookEvent.lease_expires_at > now,
        )
        .with_for_update()
    )
    if current is None:
        raise RuntimeError("delivery_lease_lost")
    return now


async def process_one_delivery(session_factory, worker_id: str) -> bool:
    """Claim and process one inbox item; expired claims are safe to recover."""
    claimed = await _claim_delivery(session_factory, worker_id)
    if claimed is None:
        return False
    event_id, token, attempt = claimed
    try:
        async with session_factory() as db:
            event = await db.scalar(
                select(DeliveryWebhookEvent)
                .where(DeliveryWebhookEvent.id == event_id)
                .with_for_update()
            )
            if event is None or event.lease_token != token or event.status != "processing":
                return True
            await _assert_delivery_lease(db, event_id, token)
            integration = await db.get(Integration, event.integration_id)
            if integration is None:
                raise RuntimeError("integration_missing")
            if event.payload is None:
                raise RuntimeError("delivery_payload_missing")
            payload = json.loads(event.payload)
            await _dispatch_delivery(
                db,
                integration,
                payload,
                event_type=event.event_type,
                delivery_id=event.delivery_id,
            )
            processed_at = await _assert_delivery_lease(db, event_id, token)
            event.status = "processed"
            event.processed_at = processed_at
            event.payload_expires_at = event.processed_at + timedelta(
                days=WEBHOOK_PAYLOAD_RETENTION_DAYS,
            )
            event.lease_owner = None
            event.lease_token = None
            event.lease_expires_at = None
            event.error_detail = None
            await db.commit()
    except Exception as exc:  # noqa: BLE001 - failure is persisted for retry/dead-letter.
        await _record_delivery_failure(session_factory, event_id, token, attempt, exc)
    return True


async def purge_expired_delivery_payloads(db: AsyncSession) -> int:
    """Retain delivery hashes and status while deleting expired event bodies."""
    from app.execution.jobs import database_now

    now = await database_now(db)
    result = await db.execute(
        update(DeliveryWebhookEvent)
        .where(
            DeliveryWebhookEvent.payload.is_not(None),
            DeliveryWebhookEvent.payload_expires_at.is_not(None),
            DeliveryWebhookEvent.payload_expires_at <= now,
            DeliveryWebhookEvent.status.in_(["processed", "dead_letter"]),
        )
        .values(payload=None)
    )
    return int(getattr(result, "rowcount", 0) or 0)
