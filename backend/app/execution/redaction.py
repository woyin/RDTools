"""Credential and model-reasoning filtering at durable execution boundaries."""

import json
import re
from typing import Any

_PRIVATE_KEYS = {"apikey", "password", "secret", "clientsecret", "credential", "token",
                 "accesstoken", "authorization", "cookie", "privatekey"}
_REASONING_KEYS = {"thought", "reasoning", "reasoningcontent", "chainofthought"}


def redact_execution_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: ("[REDACTED]" if re.sub(r"[_-]", "", str(key).lower()) in _PRIVATE_KEYS
                      else "[OMITTED]" if re.sub(r"[_-]", "", str(key).lower()) in _REASONING_KEYS
                      else redact_execution_value(item)) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_execution_value(item) for item in value]
    if isinstance(value, str):
        return _redact_text(value)
    return value


def _redact_text(value: str) -> str:
    value = re.sub(r"(?is)<think>.*?</think>", "[OMITTED]", value)
    value = re.sub(r"(?i)\bBearer\s+[^\s\"'<>]+", "Bearer [REDACTED]", value)
    value = re.sub(r"\bsk-[A-Za-z0-9_-]{8,}", "[REDACTED]", value)
    value = re.sub(r"(?i)((?:api[_-]?key|password|secret|token)\s*[:=]\s*)[\"']?[^\s,;\"'<>]+",
                   r"\1[REDACTED]", value)
    value = re.sub(r"(https?://)[^/@\s]+:[^/@\s]+@", r"\1[REDACTED]@", value)
    return value


def redact_execution_text(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        parsed = json.loads(value)
    except (ValueError, TypeError):
        return _redact_text(value)
    return json.dumps(redact_execution_value(parsed), ensure_ascii=False)
