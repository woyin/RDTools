"""Backward-compatible attachment scope helper."""

from app.core.entity_scope import resolve_entity_project_id as resolve_attachment_project_id

__all__ = ["resolve_attachment_project_id"]
