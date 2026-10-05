"""Base AI service with shared provider, db, and user context."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from uuid import UUID

from app.ai.providers.base import (
    AIInvalidResponseError,
    AIProvider,
    AIUsageContext,
    bind_usage_context,
)
from app.core.config import get_settings
from app.core.observability.logging import get_logger

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models.user import User

logger = get_logger("app.ai.services.base")

#: Error code for a model answer that is not usable structured JSON.
INVALID_JSON_RESPONSE_CODE = "ai_invalid_json_response"


def get_provider() -> AIProvider:
    """Resolve the configured AI provider."""
    settings = get_settings()
    if settings.ai.stub_responses is True:
        from app.ai.providers.e2e_stub import E2EStubProvider
        return E2EStubProvider()
    provider_name = settings.ai.default_provider
    if provider_name == "openai":
        from app.ai.providers.openai_provider import OpenAIProvider
        return OpenAIProvider()
    elif provider_name == "anthropic":
        from app.ai.providers.anthropic_provider import AnthropicProvider
        return AnthropicProvider()
    elif provider_name == "google":
        from app.ai.providers.google_provider import GoogleAIProvider
        return GoogleAIProvider()
    elif provider_name == "local":
        from app.ai.providers.local_provider import LocalProvider
        return LocalProvider()
    raise ValueError(f"Unknown AI provider: {provider_name}")


class BaseAIService:
    """Shared foundation for all AI domain services."""

    def __init__(
        self,
        provider: AIProvider | None = None,
        *,
        db: AsyncSession | None = None,
        current_user: User | None = None,
        feature: str | None = None,
        usage_context: AIUsageContext | None = None,
    ) -> None:
        current_user_id = getattr(current_user, "id", None)
        if usage_context is None:
            usage_context = AIUsageContext(
                task_type=feature or "ai_service",
                user_id=current_user_id if isinstance(current_user_id, UUID) else None,
            )
        elif usage_context.user_id is None and isinstance(
            current_user_id, UUID
        ):
            usage_context = replace(usage_context, user_id=current_user_id)
        self.usage_context = usage_context
        self.provider = bind_usage_context(provider or get_provider(), self.usage_context)
        self.db = db
        self.current_user = current_user
        self.feature = feature

    def _parse_json(self, response: str) -> dict[str, Any]:
        """Parse a JSON completion; a non-JSON answer is an explicit failure.

        R6-F01: never wrap unparseable text in ``{"raw_response": ...}`` and
        hand it back as if it were a structured result. Callers get
        ``AIInvalidResponseError`` (HTTP 502) instead, so no user-visible
        feature can mistake raw prose for model-generated fields.
        """
        try:
            # Accept only a complete JSON code block, never surrounding prose.
            fenced = re.fullmatch(r"\s*```(?:json)?\s*\n(.*?)\n\s*```\s*", response, re.DOTALL)
            content = fenced.group(1) if fenced else response
            parsed = json.loads(content)
        except (json.JSONDecodeError, TypeError) as exc:
            raise AIInvalidResponseError(
                INVALID_JSON_RESPONSE_CODE,
                "上游 AI 未返回合法 JSON，结果已拒绝；原始输入已保留，请重试。",
            ) from exc
        if not isinstance(parsed, dict):
            raise AIInvalidResponseError(
                INVALID_JSON_RESPONSE_CODE,
                "上游 AI 返回的 JSON 不是对象，结果已拒绝；原始输入已保留，请重试。",
            )
        return parsed

    def _structured_response_options(self) -> dict[str, Any]:
        """Use JSON mode; bound GLM reasoning for extraction workloads."""
        options: dict[str, Any] = {"response_format": {"type": "json_object"}}
        model = getattr(self.provider, "model", "")
        if isinstance(model, str) and any(name in model for name in ("glm-5.3", "glm-5.2")):
            options["reasoning_effort"] = "low"
        return options

    def _ensure_db(self) -> AsyncSession:
        """Return db session or raise if not available."""
        if not self.db:
            raise ValueError("Database session not available for this operation")
        return self.db

    def _has_db(self) -> bool:
        """Check if db session is available."""
        return self.db is not None
