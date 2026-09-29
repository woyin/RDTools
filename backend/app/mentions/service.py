"""JR-U02: @mentions in markdown content (comments, work item descriptions).

Storage format is a stable user reference: ``@[显示名](user:uuid)``.
Mentions of users who are not project members produce no notification.
"""

import re
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.team import ProjectMember
from app.notifications.service import create_notification
from app.notifications.work_item_events import channel_enabled as email_channel_enabled

MENTION_PATTERN = re.compile(r"@\[([^\]\n]+)\]\(user:([0-9a-fA-F]{32}|[0-9a-fA-F-]{36})\)")


def extract_mention_ids(text: str | None) -> list[uuid.UUID]:
    """Ordered unique user ids referenced by mention syntax."""
    if not text:
        return []
    ids: list[uuid.UUID] = []
    for match in MENTION_PATTERN.finditer(text):
        try:
            user_id = uuid.UUID(match.group(2))
        except ValueError:
            continue
        if user_id not in ids:
            ids.append(user_id)
    return ids


async def resolve_project_mention_ids(
    db: AsyncSession, text: str | None, project_id: uuid.UUID | None
) -> set[uuid.UUID]:
    """Mention ids narrowed to actual project members (project owner included).

    Mentions of non-members are ignored rather than rejected so a stale
    reference can never block a save.
    """
    ids = extract_mention_ids(text)
    if not ids or project_id is None:
        return set()
    result = await db.execute(
        select(ProjectMember.user_id).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id.in_(ids),
        )
    )
    member_ids = set(result.scalars().all())
    owner_result = await db.execute(
        select(Project.owner_id).where(Project.id == project_id)
    )
    owner_id = owner_result.scalar_one_or_none()
    if owner_id is not None:
        member_ids.add(owner_id)
    return member_ids & set(ids)


async def notify_new_mentions(
    db: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    old_text: str | None,
    new_text: str | None,
    actor,
    entity_label: str,
    related_entity_type: str | None = None,
    related_entity_id=None,
) -> int:
    """Create mentioned notifications for mentions added by this edit.

    ``old_text`` is the previous content (empty for creation); only users
    newly mentioned relative to it are notified, and the actor never
    notifies themselves. Returns the number of notifications created.
    """
    if project_id is None:
        return 0
    old_ids = await resolve_project_mention_ids(db, old_text, project_id)
    new_ids = await resolve_project_mention_ids(db, new_text, project_id)
    actor_name = getattr(actor, "full_name", None) or getattr(actor, "username", "有人")
    notified = 0
    for user_id in sorted(new_ids - old_ids, key=str):
        if actor is not None and user_id == actor.id:
            continue
        notification = await create_notification(
            db,
            project_id,
            f"{actor_name} 提及了你",
            f"{actor_name} 在「{entity_label}」中提及了你",
            recipient_id=user_id,
            related_entity_type=related_entity_type,
            related_entity_id=related_entity_id,
            mention_context="mention.added",
        )
        # JR-U09: mention emails ride the same durable outbox.
        from app.notifications.email.outbox import enqueue_email

        if await email_channel_enabled(db, user_id, "mention.added", project_id, channel="email"):
            mention_link = None
            if related_entity_type == "work_item" and related_entity_id is not None:
                from app.models.work_item import WorkItem

                item = await db.get(WorkItem, related_entity_id)
                if item is not None and item.key:
                    mention_link = f"/browse/{item.key}"
            await enqueue_email(
                db,
                notification,
                user_id,
                prefix="提及",
                link=mention_link,
            )
        notified += 1
    return notified
