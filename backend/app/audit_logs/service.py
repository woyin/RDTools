"""Audit log service — append-only logging of domain actions."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.core.actor import ActorType
from app.core.observability.logging import get_logger

logger = get_logger("app.audit_logs.service")


class AuditService:
    """Static helper to create audit log entries."""

    @staticmethod
    async def log_action(
        db: AsyncSession,
        *,
        user_id: uuid.UUID | None = None,
        action: str,
        entity_type: str,
        entity_id: str | None = None,
        changes: dict[str, Any] | None = None,
        request: Request | None = None,
        actor_type: str | None = None,
    ) -> AuditLog:
        """Create an audit log entry. Changes dict is stored as JSON string.

        ``actor_type`` defaults to ``human``; automation contexts pass ``system`` explicitly.
        """
        ip_address: str | None = None
        user_agent: str | None = None

        if request is not None:
            ip_address = request.client.host if request.client else None
            user_agent = request.headers.get("user-agent")

        changes_str = json.dumps(changes, ensure_ascii=False, default=str) if changes else None

        entry = AuditLog(
            user_id=user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            changes=changes_str,
            ip_address=ip_address,
            user_agent=user_agent,
            actor_type=actor_type or ActorType.human.value,
        )
        db.add(entry)
        await db.flush()
        return entry

    @staticmethod
    async def log_work_item_mutation(
        db: AsyncSession,
        *,
        user_id: uuid.UUID | None,
        action: str,
        entity_id: str,
        entrypoint: str,
        from_status: str | None = None,
        to_status: str | None = None,
        before_revision: int | None = None,
        after_revision: int | None = None,
        changed_fields: list[str] | None = None,
        extra: dict[str, Any] | None = None,
        actor_type: str | None = None,
    ) -> AuditLog:
        """One structured audit row per governed work item mutation.

        Records actor attribution (user id + actor type), the entry point
        that drove the change, before/after status and revision, and the
        correlation id of the enclosing request (when an execution context
        is active). It flushes in the caller's transaction: a failed audit
        aborts the business write, and a rolled-back write leaves no audit.
        """
        from app.core.execution_context import get_execution_context

        context = get_execution_context()
        payload: dict[str, Any] = {
            "entrypoint": entrypoint,
            "from_status": from_status,
            "to_status": to_status,
            "before_revision": before_revision,
            "after_revision": after_revision,
            "changed_fields": changed_fields or [],
            "correlation_id": context.correlation_id if context else None,
        }
        if extra:
            payload.update(extra)
        return await AuditService.log_action(
            db,
            user_id=user_id,
            action=action,
            entity_type="work_item",
            entity_id=entity_id,
            changes=payload,
            actor_type=actor_type,
        )
