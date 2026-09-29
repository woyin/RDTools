"""JR-U08: work item notification events and auto-watch.

Auto-watch rules: reporter, owner, commenters and mentioned users watch a
work item automatically. Watchers receive in-app notifications for
assignment, status changes and new comments. The actor never receives a
notification for their own action, and several changes inside one
transaction merge into a single notification per recipient
(``notify_work_item_changes`` takes the already-merged change list).
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification_preference import NotificationPreference
from app.models.user import User
from app.models.watch import Watch
from app.notifications.service import create_notification

WORK_ITEM_ENTITY = "work_item"


async def ensure_watch(
    db: AsyncSession, user_id: uuid.UUID, entity_id: uuid.UUID, *, entity_type: str = WORK_ITEM_ENTITY
) -> None:
    """Auto-watch an entity; idempotent (JR-U08)."""
    if user_id is None:
        return
    existing = await db.scalar(
        select(Watch.id).where(
            Watch.user_id == user_id,
            Watch.entity_type == entity_type,
            Watch.entity_id == entity_id,
        )
    )
    if existing is None:
        db.add(Watch(user_id=user_id, entity_type=entity_type, entity_id=entity_id))


async def watcher_ids(
    db: AsyncSession, entity_id: uuid.UUID, *, entity_type: str = WORK_ITEM_ENTITY
) -> set[uuid.UUID]:
    result = await db.execute(
        select(Watch.user_id).where(
            Watch.entity_type == entity_type,
            Watch.entity_id == entity_id,
        )
    )
    return set(result.scalars().all())


async def channel_enabled(
    db: AsyncSession,
    user_id: uuid.UUID,
    event_type: str,
    project_id: uuid.UUID | None,
    *,
    channel: str = "in_app",
) -> bool:
    """Per-user, per-event, per-channel gate from notification preferences.

    No preference row means enabled (opt-out model). A disabled row turns
    the event off; a row with explicit channels only allows those channels.
    A project-specific row wins over a global one.
    """
    result = await db.execute(
        select(NotificationPreference)
        .where(
            NotificationPreference.user_id == user_id,
            NotificationPreference.event_type == event_type,
            NotificationPreference.enabled.is_(False),
        )
        .order_by(NotificationPreference.project_id.desc().nulls_last())
    )
    for pref in result.scalars().all():
        if pref.project_id is None or pref.project_id == project_id:
            if pref.channels:
                allowed = [c.strip() for c in pref.channels.split(",") if c.strip()]
                if channel not in allowed:
                    return False
            return False
    # No disabled row: check an enabled row with explicit channels, if any.
    result = await db.execute(
        select(NotificationPreference)
        .where(
            NotificationPreference.user_id == user_id,
            NotificationPreference.event_type == event_type,
            NotificationPreference.enabled.is_(True),
        )
        .order_by(NotificationPreference.project_id.desc().nulls_last())
    )
    for pref in result.scalars().all():
        if pref.project_id is None or pref.project_id == project_id:
            if pref.channels:
                allowed = [c.strip() for c in pref.channels.split(",") if c.strip()]
                return channel in allowed
            return True
    return True


async def notify_users(
    db: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    event_type: str,
    actor: User | None,
    recipient_ids,
    title_for,
    message_for,
    related_entity_type: str | None = None,
    related_entity_id: uuid.UUID | None = None,
    email_prefix: str | None = None,
    email_link: str | None = None,
) -> int:
    """Create in-app notifications for each eligible recipient.

    ``title_for``/``message_for`` are callables receiving the recipient id.
    The actor is never notified; recipients with the event disabled on the
    in_app channel are skipped. Returns the number created.
    """
    actor_id = actor.id if actor is not None else None
    if project_id is None:
        return 0
    created = 0
    for user_id in sorted(set(recipient_ids), key=str):
        if user_id is None or user_id == actor_id:
            continue
        if not await channel_enabled(db, user_id, event_type, project_id):
            continue
        notification = await create_notification(
            db,
            project_id,
            title_for(user_id),
            message_for(user_id),
            recipient_id=user_id,
            related_entity_type=related_entity_type,
            related_entity_id=related_entity_id,
            mention_context=event_type,
        )
        created += 1
        # JR-U09: email rides the durable outbox; only when SMTP is configured
        # and the recipient left the email channel enabled for this event.
        if email_prefix:
            from app.notifications.email.outbox import enqueue_email

            if await channel_enabled(db, user_id, event_type, project_id, channel="email"):
                await enqueue_email(
                    db,
                    notification,
                    user_id,
                    prefix=email_prefix,
                    link=email_link,
                )
    return created


async def notify_watchers_of_changes(
    db: AsyncSession,
    *,
    work_item,
    actor: User | None,
    event_type: str,
    changes: list[str],
    exclude_ids=(),
    email_prefix: str | None = None,
) -> int:
    """Notify watchers of a work item about merged changes (JR-U08).

    ``changes`` already holds every change of the transaction; each watcher
    receives exactly one notification whose message lists them all.
    """
    ids = await watcher_ids(db, work_item.id)
    ids -= set(exclude_ids)
    if not ids:
        return 0
    label = work_item.key or str(work_item.id)
    summary = "；".join(changes)
    actor_name = getattr(actor, "full_name", None) or getattr(actor, "username", "有人")
    permalink = f"/browse/{work_item.key}" if getattr(work_item, "key", None) else None
    return await notify_users(
        db,
        project_id=work_item.project_id,
        event_type=event_type,
        actor=actor,
        recipient_ids=ids,
        title_for=lambda uid: f"{actor_name} 更新了 {label}",
        message_for=lambda uid: f"{actor_name} 更新了「{work_item.title}」：{summary}",
        related_entity_type=WORK_ITEM_ENTITY,
        related_entity_id=work_item.id,
        email_prefix=email_prefix,
        email_link=permalink,
    )
