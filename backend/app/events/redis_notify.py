"""Redis pubsub notification adapter (R19).

Per the events ADR: Redis is ONLY a best-effort notification channel — it
carries hints (run_id + latest seq), never the only copy of an event. The
durable facts live in run_events/agent_run_steps (R14). Receivers that miss
a notification or find Redis down fall back to bounded database polling.

Graceful degradation: if redis-py is unavailable or the connection fails,
notification silently no-ops and consumers rely on polling.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.core.observability.logging import get_logger

logger = get_logger("app.events.redis_notify")

CHANNEL_PREFIX = "rdtools:run-events:"
NOTIFY_TIMEOUT_SECONDS = 2


def _redis_client():
    """Return a redis client or None when the dependency/config is absent."""
    try:
        import redis  # type: ignore[import-not-found]
    except ImportError:
        return None
    from app.core.config import get_settings

    url = getattr(
        getattr(get_settings(), "events", None), "redis_url", None
    ) if hasattr(get_settings(), "events") else None
    if not url:
        return None
    try:
        return redis.Redis.from_url(url, socket_timeout=NOTIFY_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001
        return None


async def notify_run_event(
    run_id: uuid.UUID,
    *,
    seq: int,
    type: str,
    attempt: int = 1,
) -> bool:
    """Publish a run-event hint. Best-effort; returns whether published."""
    client = _redis_client()
    if client is None:
        return False
    try:
        client.publish(
            f"{CHANNEL_PREFIX}{run_id}",
            json.dumps({"run_id": str(run_id), "seq": seq, "type": type, "attempt": attempt}),
        )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("redis notify failed (falling back to polling): %s", exc)
        return False


async def subscribe_run_hints(
    run_id: uuid.UUID,
) -> Any | None:
    """Yield notification hints for a run, or None when Redis is unusable."""
    client = _redis_client()
    if client is None:
        return None
    try:
        pubsub = client.pubsub(ignore_subscribe_messages=True)
        pubsub.subscribe(f"{CHANNEL_PREFIX}{run_id}")
        return pubsub
    except Exception as exc:  # noqa: BLE001
        logger.warning("redis subscribe failed: %s", exc)
        return None
