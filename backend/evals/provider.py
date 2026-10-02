"""Bounded, measured calls through the production OpenAI-compatible adapter."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any

import httpx
from openai import AsyncOpenAI

from app.ai.providers.openai_provider import OpenAIProvider
from app.core.config import OpenAIProviderConfig
from evals.config import ModelConfig


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()


@dataclass(frozen=True)
class Limits:
    max_calls: int = 24
    max_output_tokens: int = 2048
    max_input_bytes: int = 30000
    timeout_seconds: float = 60

    def __post_init__(self):
        if min(self.max_calls, self.max_output_tokens, self.max_input_bytes,
               self.timeout_seconds) <= 0:
            raise ValueError("所有调用限额必须大于零")


class EvalCallError(RuntimeError):
    """Only a safe classification crosses the model adapter boundary."""


class EvaluationProvider(OpenAIProvider):
    """Sequential-only evaluation adapter, never used by the production server.

    Captures provider-reported usage (unknown remains null), disables automatic
    retries, and records every response, including fallback-causing responses.
    Inherited chat_completion is the production request/response implementation.
    """

    def __init__(
        self, config: ModelConfig, limits: Limits, *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.config = config
        self.limits = limits
        self.calls: list[dict[str, Any]] = []
        self.requests_sent = 0
        self._receipt: dict[str, Any] = {}
        http_client = httpx.AsyncClient(
            transport=transport, trust_env=False, follow_redirects=False,
            event_hooks={"response": [self._capture_receipt]},
        )
        client = AsyncOpenAI(
            api_key=config.api_key, base_url=config.api_base, max_retries=0,
            timeout=limits.timeout_seconds, http_client=http_client,
        )
        super().__init__(
            OpenAIProviderConfig(api_base=config.api_base, api_key=config.api_key,
                                 model=config.model), client=client,
        )

    def redact(self, value: Any) -> Any:
        if isinstance(value, str):
            return value.replace(self.config.api_key, "[REDACTED]")
        if isinstance(value, list):
            return [self.redact(v) for v in value]
        if isinstance(value, dict):
            return {self.redact(k): self.redact(v) for k, v in value.items()}
        return value

    async def _capture_receipt(self, response: httpx.Response) -> None:
        # Error bodies are only classified against fixed labels, never retained.
        self._receipt["http_status"] = response.status_code
        if not response.is_success:
            await response.aread()
            for signature, label in (
                ("auth_unavailable", "auth_unavailable"),
                ("empty response content", "empty_response_content"),
                ("rate_limit", "rate_limited"),
            ):
                if signature in response.text:
                    self._receipt["upstream_reason"] = label
                    break
            return
        await response.aread()
        try:
            data = response.json()
            self._receipt["response_body_hash"] = digest(data)
            self._receipt["response_envelope"] = "standard"
            if isinstance(data.get("data"), dict) and data.get("success") is not False:
                data = data["data"]
                self._receipt["response_envelope"] = "data"
            self._receipt["response_has_choices"] = isinstance(data.get("choices"), list)
            self._receipt["upstream_error"] = bool(data.get("error"))
            usage = data.get("usage")
            fields = ("prompt_tokens", "completion_tokens", "total_tokens")
            if isinstance(usage, dict) and all(
                type(usage.get(k)) is int and usage[k] >= 0 for k in fields
            ):
                self._receipt["usage"] = {k: usage[k] for k in fields}
            self._receipt["served_model"] = str(data.get("model", ""))[:200] or None
            self._receipt["response_id"] = str(data.get("id", ""))[:200] or None
            choices = data.get("choices") or []
            self._receipt["finish_reason"] = choices[0].get("finish_reason") if choices else None
        except (ValueError, TypeError, AttributeError, IndexError):
            pass  # The product adapter remains responsible for response parsing.

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        start = time.perf_counter()
        record: dict[str, Any] = {
            "request_hash": digest(messages), "usage": None, "served_model": None,
            "raw_response": None, "sent": False, "status": "limited",
            "max_tokens": min(kwargs.get("max_tokens", 4096), self.limits.max_output_tokens),
            "temperature": kwargs.get("temperature", 0.7),
            "reasoning_effort": kwargs.get("reasoning_effort"),
            "response_format_type": kwargs.get("response_format", {}).get("type") if isinstance(kwargs.get("response_format", {}), dict) else None,
        }
        self._receipt = {}
        try:
            if self.requests_sent >= self.limits.max_calls:
                record["error"] = "max_calls_exhausted"
                raise EvalCallError("max_calls_exhausted")
            if len(json.dumps(messages, ensure_ascii=False).encode()) > self.limits.max_input_bytes:
                record["error"] = "max_input_bytes_exceeded"
                raise EvalCallError("max_input_bytes_exceeded")
            self.requests_sent += 1
            record["sent"] = True
            async with asyncio.timeout(self.limits.timeout_seconds):
                raw = await super().chat_completion(
                    messages, **{**kwargs, "max_tokens": record["max_tokens"]},
                )
            record.update(status="ok", raw_response=self.redact(raw), response_hash=digest(raw))
            return raw
        except EvalCallError:
            raise
        except Exception as exc:
            record.update(status="provider_error", error=type(exc).__name__)
            if isinstance(getattr(exc, "status_code", None), int):
                record["http_status"] = exc.status_code  # type: ignore[attr-defined]
            raise EvalCallError(type(exc).__name__) from None
        finally:
            record.update(self.redact(self._receipt))
            record["latency_seconds"] = round(time.perf_counter() - start, 4)
            self.calls.append(record)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.client.close()
