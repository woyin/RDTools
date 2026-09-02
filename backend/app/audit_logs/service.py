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
