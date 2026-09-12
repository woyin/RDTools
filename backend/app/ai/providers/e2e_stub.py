"""Deterministic AI provider for browser/E2E tests ONLY (O01).

Activated exclusively by ``ai.stub_responses=true`` in a TEST configuration.
The production safety validator refuses this flag in production, so a real
deployment can never answer model calls with canned responses.
"""

from __future__ import annotations

import json
from typing import AsyncGenerator

from app.ai.providers.base import AIProvider

# Fixed contract-shaped responses per prompt substring; the generic fallback
# keeps every other AI feature deterministically "successful but empty".
_FIXED = {
    "test_case": json.dumps(
        {"test_cases": [{"title": "E2E 用例一", "steps": "1. 打开", "expected": "成功"}]},
        ensure_ascii=False,
    ),
    "intake": json.dumps(
        {"title": "E2E 事项", "description": "来自固定响应", "type": "task"},
        ensure_ascii=False,
    ),
    "schedule": json.dumps({"sprint_items": []}, ensure_ascii=False),
}


def _fixed_for(prompt: str) -> str:
    for key, payload in _FIXED.items():
        if key in prompt:
            return payload
    return json.dumps({"raw_response": "e2e-stub"}, ensure_ascii=False)


class E2EStubProvider(AIProvider):
    """Returns fixed strings; never touches the network."""

    model = "e2e-stub"

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        prompt = " ".join(m.get("content", "") for m in messages)
        return _fixed_for(prompt)

    async def stream_completion(self, messages: list[dict[str, str]], **kwargs) -> AsyncGenerator[str, None]:
        yield await self.chat_completion(messages, **kwargs)
