"""Outbox worker: drain due email rows with retry and failure recording (JR-U09).

process_email_outbox is called by the background loop started in the app
lifespan (and directly by tests against a local SMTP server). Each message
send is committed independently so one poisoned mail cannot block others.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta


from app.core.config import get_settings
from app.core.observability.logging import get_logger
from app.models.email_outbox import EmailOutboxStatus
from app.notifications.email.outbox import due_outbox_rows, is_email_configured
from app.notifications.email.sender import send_email_message

logger = get_logger("app.notifications.email")

OUTBOX_MAX_ATTEMPTS = 5
OUTBOX_BACKOFF_SECONDS = (30, 120, 600, 1800, 3600)


def _backoff_after(attempts: int) -> timedelta:
    index = min(max(attempts, 1), len(OUTBOX_BACKOFF_SECONDS)) - 1
    return timedelta(seconds=OUTBOX_BACKOFF_SECONDS[index])


async def process_email_outbox(session_factory, *, now: datetime | None = None, limit: int = 50) -> dict[str, int]:
    """Send all due outbox rows. Returns {sent, retried, failed} counts."""
    now = now or datetime.now(UTC)
    stats = {"sent": 0, "retried": 0, "failed": 0}
    if not is_email_configured():
        return stats
    config = get_settings().email

    async with session_factory() as db:
        rows = await due_outbox_rows(db, now=now, limit=limit)
        for row in rows:
            try:
                # smtplib is synchronous; run it in a thread so the asyncio
                # loop (and the SMTP server on the other end) keeps flowing.
                await asyncio.to_thread(send_email_message, config, row)
            except Exception as exc:  # noqa: BLE001 - record every SMTP failure
                row.attempts += 1
                row.last_error = f"{type(exc).__name__}: {exc}"[:2000]
                if row.attempts >= OUTBOX_MAX_ATTEMPTS:
                    row.status = EmailOutboxStatus.failed.value
                    row.next_attempt_at = None
                    stats["failed"] += 1
                    logger.warning("email outbox permanently failed: id=%s error=%s", row.id, row.last_error)
                else:
                    row.next_attempt_at = now + _backoff_after(row.attempts)
                    stats["retried"] += 1
                    logger.info("email outbox retry scheduled: id=%s attempts=%s", row.id, row.attempts)
            else:
                row.attempts += 1  # count the successful delivery attempt too
                row.status = EmailOutboxStatus.sent.value
                row.sent_at = now
                row.last_error = None
                row.next_attempt_at = None
                stats["sent"] += 1
            await db.commit()
    return stats


async def email_outbox_loop(session_factory, *, stop_event: asyncio.Event, poll_seconds: float = 5.0) -> None:
    """Continuously drain the outbox until the process stops."""
    if poll_seconds <= 0:
        raise ValueError("poll_seconds must be positive")
    logger.info("email outbox worker started")
    while not stop_event.is_set():
        try:
            await process_email_outbox(session_factory)
            delay = poll_seconds
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("email outbox tick failed")
            delay = min(poll_seconds, 5.0)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except TimeoutError:
            continue
