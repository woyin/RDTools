"""Redis pubsub transport for best-effort run-event hints (R19).

Redis messages contain only ``run_id`` and ``seq``. RunEvent rows remain the
source of truth, and subscribers poll the database on a bounded interval even
when Redis is connected so a missed notification cannot stall the stream.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import uuid
from typing import Any

from app.core.observability.logging import get_logger

logger = get_logger("app.events.redis_notify")

CHANNEL_PREFIX = "rdtools:run-events:"
PROJECT_CHANNEL_PREFIX = "rdtools:project-events:"
NOTIFY_TIMEOUT_SECONDS = 2.0
_clients: dict[str, Any] = {}


def _redis_client():
    """Return a cached async client or ``None`` when Redis is disabled."""
    from app.core.config import get_settings

    url = get_settings().events.redis_url.strip()
    if not url:
        return None
    if url in _clients:
        return _clients[url]
    try:
        import redis.asyncio as redis
    except ImportError:
        return None
    try:
        client = redis.Redis.from_url(
            url,
            socket_timeout=NOTIFY_TIMEOUT_SECONDS,
            socket_connect_timeout=NOTIFY_TIMEOUT_SECONDS,
            retry_on_timeout=False,
            decode_responses=True,
        )
    except Exception:  # noqa: BLE001
        return None
    _clients[url] = client
    return client


async def notify_run_event(run_id: uuid.UUID, *, seq: int) -> bool:
    """Publish a cursor hint after the event transaction committed."""
    client = _redis_client()
    if client is None:
        return False
    body = json.dumps({"run_id": str(run_id), "seq": seq}, separators=(",", ":"))
    try:
        await asyncio.wait_for(
            client.publish(f"{CHANNEL_PREFIX}{run_id}", body),
            timeout=NOTIFY_TIMEOUT_SECONDS,
        )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("redis notify failed (falling back to polling): %s", type(exc).__name__)
        return False


async def subscribe_run_hints(run_id: uuid.UUID) -> Any | None:
    """Subscribe to one run's cursor hints; return ``None`` on any outage."""
    client = _redis_client()
    if client is None:
        return None
    pubsub = None
    channel = f"{CHANNEL_PREFIX}{run_id}"
    try:
        pubsub = client.pubsub(ignore_subscribe_messages=False)
        await asyncio.wait_for(
            pubsub.subscribe(channel),
            timeout=NOTIFY_TIMEOUT_SECONDS,
        )
        acknowledgement = await asyncio.wait_for(
            pubsub.get_message(
                ignore_subscribe_messages=False,
                timeout=NOTIFY_TIMEOUT_SECONDS,
            ),
            timeout=NOTIFY_TIMEOUT_SECONDS + 0.25,
        )
        if (
            not isinstance(acknowledgement, dict)
            or acknowledgement.get("type") != "subscribe"
            or acknowledgement.get("channel") != channel
        ):
            raise RuntimeError("Redis did not confirm the run-event subscription")
        return pubsub
    except Exception as exc:  # noqa: BLE001
        if pubsub is not None:
            await close_run_hints(pubsub)
        logger.warning("redis subscribe failed (falling back to polling): %s", type(exc).__name__)
        return None


async def wait_for_run_hint(
    pubsub: Any,
    *,
    run_id: uuid.UUID,
    timeout: float,
) -> bool | None:
    """Return True for a valid hint, False for timeout, None on connection loss."""
    try:
        message = await asyncio.wait_for(
            pubsub.get_message(ignore_subscribe_messages=True, timeout=timeout),
            timeout=timeout + 0.25,
        )
    except TimeoutError:
        return False
    except Exception as exc:  # noqa: BLE001
        logger.warning("redis subscription failed (falling back to polling): %s", type(exc).__name__)
        return None
    if not isinstance(message, dict) or message.get("type") != "message":
        return False
    try:
        body = message.get("data")
        if isinstance(body, bytes):
            body = body.decode("utf-8")
        hint = json.loads(body) if isinstance(body, str) else {}
        return hint.get("run_id") == str(run_id) and isinstance(hint.get("seq"), int)
    except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
        return False


async def close_run_hints(pubsub: Any) -> None:
    """Release the dedicated PubSub connection without affecting other runs."""
    close = getattr(pubsub, "aclose", None) or getattr(pubsub, "close", None)
    if close is None:
        return
    try:
        result = close()
        if inspect.isawaitable(result):
            await asyncio.wait_for(result, timeout=NOTIFY_TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001
        logger.debug("redis pubsub close failed: %s", type(exc).__name__)


async def notify_project_event(project_id: uuid.UUID) -> bool:
    """Publish a project-stream cursor hint (JR-U10, best effort)."""
    client = _redis_client()
    if client is None:
        return False
    body = json.dumps({"project_id": str(project_id)}, separators=(",", ":"))
    try:
        await asyncio.wait_for(
            client.publish(f"{PROJECT_CHANNEL_PREFIX}{project_id}", body),
            timeout=NOTIFY_TIMEOUT_SECONDS,
        )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("redis notify failed (falling back to polling): %s", type(exc).__name__)
        return False


async def subscribe_project_hints(project_id: uuid.UUID) -> Any | None:
    """Subscribe to one project's stream hints; return ``None`` on any outage."""
    client = _redis_client()
    if client is None:
        return None
    pubsub = None
    channel = f"{PROJECT_CHANNEL_PREFIX}{project_id}"
    try:
        pubsub = client.pubsub(ignore_subscribe_messages=False)
        await asyncio.wait_for(
            pubsub.subscribe(channel),
            timeout=NOTIFY_TIMEOUT_SECONDS,
        )
        acknowledgement = await asyncio.wait_for(
            pubsub.get_message(
                ignore_subscribe_messages=False,
                timeout=NOTIFY_TIMEOUT_SECONDS,
            ),
            timeout=NOTIFY_TIMEOUT_SECONDS + 0.25,
        )
        if (
            not isinstance(acknowledgement, dict)
            or acknowledgement.get("type") != "subscribe"
            or acknowledgement.get("channel") != channel
        ):
            raise RuntimeError("Redis did not confirm the project-event subscription")
        return pubsub
    except Exception as exc:  # noqa: BLE001
        if pubsub is not None:
            await close_project_hints(pubsub)
        logger.warning("redis subscribe failed (falling back to polling): %s", type(exc).__name__)
        return None


async def wait_for_project_hint(
    pubsub: Any,
    *,
    project_id: uuid.UUID,
    timeout: float,
) -> bool | None:
    """Return True for a valid hint, False for timeout, None on connection loss."""
    try:
        message = await asyncio.wait_for(
            pubsub.get_message(ignore_subscribe_messages=True, timeout=timeout),
            timeout=timeout + 0.25,
        )
    except TimeoutError:
        return False
    except Exception as exc:  # noqa: BLE001
        logger.warning("redis subscription failed (falling back to polling): %s", type(exc).__name__)
        return None
    if not isinstance(message, dict) or message.get("type") != "message":
        return False
    try:
        body = message.get("data")
        if isinstance(body, bytes):
            body = body.decode("utf-8")
        hint = json.loads(body) if isinstance(body, str) else {}
        return hint.get("project_id") == str(project_id)
    except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
        return False


async def close_project_hints(pubsub: Any) -> None:
    """Release the dedicated PubSub connection without affecting others."""
    close = getattr(pubsub, "aclose", None) or getattr(pubsub, "close", None)
    if close is None:
        return
    try:
        result = close()
        if inspect.isawaitable(result):
            await asyncio.wait_for(result, timeout=NOTIFY_TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001
        logger.debug("redis pubsub close failed: %s", type(exc).__name__)


async def close_redis_notify() -> None:
    """Close cached clients during Web/worker shutdown."""
    clients = list(_clients.values())
    _clients.clear()
    for client in clients:
        close = getattr(client, "aclose", None) or getattr(client, "close", None)
        if close is None:
            continue
        try:
            result = close()
            if inspect.isawaitable(result):
                await asyncio.wait_for(result, timeout=NOTIFY_TIMEOUT_SECONDS)
        except Exception as exc:  # noqa: BLE001
            logger.debug("redis client close failed: %s", type(exc).__name__)
