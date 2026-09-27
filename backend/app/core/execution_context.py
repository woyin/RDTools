"""Immutable per-request execution context.

Carries the authenticated identity, entry point, API-key scopes, and a
correlation id through a ContextVar, so authorization and audit code can
answer "who is acting, from where, with which limits" without threading
parameters through every call. The context is built once per request from
the authentication result (HTTP dependency or MCP auth middleware) and its
ContextVar token is reset when the request ends.
"""

from __future__ import annotations

import json
import uuid
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any

from app.core.actor import ActorType


class MalformedScopeError(ValueError):
    """An API-key scope column is not a JSON list of strings."""


def parse_scope_list(raw: str | None) -> tuple[str, ...]:
    """Parse one scope column ("[]", JSON list of strings) strictly.

    ``None`` and empty storage mean an empty scope list. Anything that is not
    a JSON array of strings is malformed and must be rejected by the caller,
    not silently treated as unrestricted.
    """
    if raw is None or raw == "":
        return ()
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MalformedScopeError(f"scope is not valid JSON: {exc}") from exc
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise MalformedScopeError("scope must be a JSON list of strings")
    return tuple(value)


@dataclass(frozen=True)
class ExecutionScopes:
    """API-key scopes attached to the request identity.

    Empty sets mean "no additional restriction" — the pre-scope behavior.
    They never widen project membership or object permissions; effective
    access is the intersection of scope, role, and object-level permission.
    """

    projects: frozenset[str] = frozenset()
    entities: frozenset[str] = frozenset()
    projects_are_restricted: bool = False
    entities_are_restricted: bool = False

    def __post_init__(self) -> None:
        # Preserve the convenient direct constructor while allowing an empty
        # set to mean "deny all" after intersecting two restricted scopes.
        if self.projects and not self.projects_are_restricted:
            object.__setattr__(self, "projects_are_restricted", True)
        if self.entities and not self.entities_are_restricted:
            object.__setattr__(self, "entities_are_restricted", True)

    @classmethod
    def from_columns(
        cls, scope_projects: str | None, scope_entities: str | None
    ) -> "ExecutionScopes":
        return cls(
            projects=frozenset(parse_scope_list(scope_projects)),
            entities=frozenset(parse_scope_list(scope_entities)),
        )

    @classmethod
    def from_lists(
        cls, scope_projects: list[str] | None, scope_entities: list[str] | None
    ) -> "ExecutionScopes":
        """Build from already-parsed scope lists (the MCP auth result shape)."""
        return cls(
            projects=frozenset(scope_projects or ()),
            entities=frozenset(scope_entities or ()),
        )

    @classmethod
    def unrestricted(cls) -> "ExecutionScopes":
        return cls()

    def restricts_projects(self) -> bool:
        return self.projects_are_restricted

    def restricts_entities(self) -> bool:
        return self.entities_are_restricted

    def intersect(self, current: "ExecutionScopes") -> "ExecutionScopes":
        """Intersect current authorization with this initiating upper bound.

        An empty stored list means that dimension adds no restriction, so an
        unrestricted side contributes the other side's limit.
        """
        projects_restricted = (
            self.projects_are_restricted or current.projects_are_restricted
        )
        entities_restricted = (
            self.entities_are_restricted or current.entities_are_restricted
        )
        projects = (
            self.projects & current.projects
            if self.projects_are_restricted and current.projects_are_restricted
            else self.projects
            if self.projects_are_restricted
            else current.projects
        )
        entities = (
            self.entities & current.entities
            if self.entities_are_restricted and current.entities_are_restricted
            else self.entities
            if self.entities_are_restricted
            else current.entities
        )
        return ExecutionScopes(
            projects=projects,
            entities=entities,
            projects_are_restricted=projects_restricted,
            entities_are_restricted=entities_restricted,
        )


@dataclass(frozen=True)
class ExecutionContext:
    """Who is acting, through which entry point, under which limits."""

    user_id: uuid.UUID
    actor_type: ActorType
    entrypoint: str
    scopes: ExecutionScopes = field(default_factory=ExecutionScopes.unrestricted)
    correlation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    api_key_id: uuid.UUID | None = None

    @classmethod
    def from_authentication(
        cls,
        user: Any,
        entrypoint: str,
        scopes: dict[str, list[str]] | None = None,
        correlation_id: str | None = None,
        api_key_id: uuid.UUID | None = None,
    ) -> "ExecutionContext":
        """Build a context from an authenticated user and its scope result.

        ``scopes`` is the parsed API-key scope mapping ({"projects": [...],
        "entities": [...]}), or None for identities without key scopes (JWT),
        which means no additional restriction.
        """
        parsed = ExecutionScopes.unrestricted()
        if scopes is not None:
            parsed = ExecutionScopes.from_lists(
                scopes.get("projects"), scopes.get("entities")
            )
        return cls(
            user_id=user.id,
            actor_type=ActorType(user.actor_type),
            entrypoint=entrypoint,
            scopes=parsed,
            correlation_id=correlation_id or uuid.uuid4().hex,
            api_key_id=api_key_id,
        )


_current_execution: ContextVar[ExecutionContext | None] = ContextVar(
    "execution_context", default=None
)


def get_execution_context() -> ExecutionContext | None:
    return _current_execution.get()


def snapshot_execution_authorization(user_id: uuid.UUID) -> dict[str, object]:
    """Persist the initiating identity and immutable scope ceiling for a run."""
    context = get_execution_context()
    if context is not None and context.user_id != user_id:
        raise PermissionError("execution identity does not match the run initiator")
    scopes = context.scopes if context is not None else ExecutionScopes.unrestricted()
    return {
        "initiator_user_id": str(user_id),
        "api_key_id": str(context.api_key_id) if context and context.api_key_id else None,
        "scope_projects": sorted(scopes.projects),
        "scope_entities": sorted(scopes.entities),
        "projects_are_restricted": scopes.restricts_projects(),
        "entities_are_restricted": scopes.restricts_entities(),
    }


def require_execution_context() -> ExecutionContext:
    """Return the active context or reject a protected call without identity."""
    context = _current_execution.get()
    if context is None:
        raise PermissionError("no execution context: request identity is missing")
    return context


def set_execution_context(context: ExecutionContext | None) -> Token:
    return _current_execution.set(context)


def reset_execution_context(token: Token) -> None:
    _current_execution.reset(token)
