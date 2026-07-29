"""Structured agent errors for the ADR-0002 error-classification layer.

One boundary throws `AgentError` explicitly today:
- `_resolve_project_workspace` (wrapping `_prepare_workspace`) clone failure
  -> `sandbox_clone_failed`

The `tool_timeout` code is defined for future use but has no throwing site
in the slice: coding-agent timeouts are captured inside `_execute` and surface
as a completed run with `status=timed_out`, never as a raised exception. A
`call_tool`-level `wait_for` wrapper would protect a scenario that cannot
currently reach the service except block, so it is deferred to thicken.

All other exceptions (LLM provider auth/rate-limit/network) are classified
by `classify_exception` in the service layer into `provider_auth` /
`llm_unavailable` / `unknown`. No retry in the slice.
"""
from __future__ import annotations

from typing import Any


# The set of codes that can land on `AgentRun.error_code`.
SANDBOX_CLONE_FAILED = "sandbox_clone_failed"
TOOL_TIMEOUT = "tool_timeout"
PROVIDER_AUTH = "provider_auth"
LLM_UNAVAILABLE = "llm_unavailable"
UNKNOWN = "unknown"


class AgentError(Exception):
    """Typed agent failure carrying a stable `code` + Chinese `user_message`.

    `code` is stored on `AgentRun.error_code`; `user_message` is surfaced to
    the UI. The original exception (if any) is preserved in `__cause__` via
    `raise AgentError(...) from exc`.
    """

    def __init__(self, code: str, user_message: str, *, cause: BaseException | None = None):
        self.code = code
        self.user_message = user_message
        if cause is not None:
            self.__cause__ = cause
        super().__init__(user_message)


def classify_exception(exc: BaseException) -> AgentError:
    """Map an arbitrary exception to an `AgentError` with a stable code.

    Used as the service-layer fallback for exceptions not already raised as
    `AgentError` by the two explicit boundaries. Provider SDK exception type
    names are matched as substrings so we don't have to import every SDK.
    """
    if isinstance(exc, AgentError):
        return exc

    name = type(exc).__name__
    module = type(exc).__module__
    text = f"{module}.{name} {exc}".lower()

    # Provider auth: OpenAI/Anthropic auth, HTTP 401/403 surfaces.
    if "auth" in text or "unauthorized" in text or "api key" in text or "401" in text:
        return AgentError(PROVIDER_AUTH, "AI 服务鉴权失败，请检查 Provider 配置。", cause=exc)
    # LLM unavailable: rate limits (429), network, server errors.
    if "rate" in text or "429" in text or "timeout" in text and "tool" not in text:
        return AgentError(LLM_UNAVAILABLE, "AI 服务暂时不可用，请稍后重试。", cause=exc)
    if "connection" in text or "unavailable" in text or "503" in text or "500" in text:
        return AgentError(LLM_UNAVAILABLE, "AI 服务暂时不可用，请稍后重试。", cause=exc)

    return AgentError(UNKNOWN, f"Agent 执行失败：{exc}", cause=exc)


def agent_error_message(exc: BaseException) -> str:
    """Convenience: classify then return the Chinese user-facing message."""
    return classify_exception(exc).user_message
