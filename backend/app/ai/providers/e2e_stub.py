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
    "需求解析专家": json.dumps(
        {"requirements": [{"title": "E2E 需求草稿", "description": "来自固定响应", "type": "requirement", "priority": "medium", "acceptance_criteria": "用户确认后创建", "reason": "E2E stub"}]},
        ensure_ascii=False,
    ),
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


def _fixed_for(prompt: str, source_parent: dict | None = None) -> str:
    if "对 6 个字段给出可解释的建议" in prompt:
        # Six-field triage stub: suggestions stay empty so adopters see "不变".
        return json.dumps(
            {
                "recommendations": [],
                "best_match": None,
                "suggested_type": "task",
                "type_reason": "E2E stub 固定建议。",
                "suggested_priority": "medium",
                "priority_reason": "E2E stub 固定建议。",
                "suggested_component_id": None,
                "component_reason": "",
                "suggested_label_ids": [],
                "label_reason": "",
                "suggested_parent_id": None,
                "parent_reason": "",
            },
            ensure_ascii=False,
        )
    if "基于事项当前字段提出可审阅的改进建议" in prompt or "仅完善输入事项" in prompt:
        return json.dumps(
            {
                "suggestions": {
                    "acceptance_criteria": {
                        "value": "用户可观察到主题切换结果。",
                        "certainty": "assumption",
                        "reason": "原事项提到主题切换，但没有说明验证方式。",
                    },
                    "clarification_questions": {
                        "value": ["切换状态是否需要在下次访问时保留？"],
                        "certainty": "question",
                        "reason": "当前描述未说明状态持久化。",
                    },
                },
                "clarification_questions": ["切换状态是否需要在下次访问时保留？"],
            },
            ensure_ascii=False,
        )
    if "将事项拆分为可交付子项" in prompt or "仅拆分父事项的直接子项" in prompt:
        parent: dict = source_parent or {}
        try:
            if source_parent is None:
                parent = json.loads(prompt.split("父事项：", 1)[1])
        except (IndexError, json.JSONDecodeError):
            pass
        child_type = "story" if parent.get("type") == "epic" else "subtask"
        return json.dumps(
            {
                "items": [
                    {
                        "id": "item-1",
                        "title": "实现主要路径",
                        "type": child_type,
                        "description": "完成事项描述中的主要用户路径。",
                        "story_points": None,
                        "estimate_basis": None,
                        "acceptance_criteria": ["主要路径按事项要求完成。"],
                        "depends_on": [],
                        "reason": "来自原事项描述。",
                    },
                    {
                        "id": "item-2",
                        "title": "验证边界情况",
                        "type": child_type,
                        "description": "验证事项描述中明确的边界条件。",
                        "story_points": None,
                        "estimate_basis": None,
                        "acceptance_criteria": ["明确的边界条件有可观察结果。"],
                        "depends_on": ["item-1"],
                        "reason": "依赖主要路径实现后验证。",
                    },
                ],
                "clarification_questions": [],
                "assumptions": [],
            },
            ensure_ascii=False,
        )
    if "根据事项描述生成可验证的验收清单" in prompt:
        return json.dumps(
            {
                "items": [
                    {"id": "criterion-1", "text": "用户可以观察到操作完成后的结果。"}
                ],
                "clarification_questions": [],
            },
            ensure_ascii=False,
        )
    if "仅执行创建操作" in prompt:
        return _FIXED["需求解析专家"]
    for key, payload in _FIXED.items():
        if key in prompt:
            return payload
    return json.dumps({"raw_response": "e2e-stub"}, ensure_ascii=False)


class E2EStubProvider(AIProvider):
    """Returns fixed strings; never touches the network."""

    model = "e2e-stub"

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        prompt = " ".join(m.get("content", "") for m in messages)
        source = {}
        if "协议版本2" in prompt:
            source = json.loads(messages[1]["content"])
        output = json.loads(_fixed_for(prompt, source.get("work_item")))
        if source:
            parent = source.get("work_item", {})
            quote = (source.get("generation_spec", {}).get("business_sources") or [source.get("raw_text") or parent.get("description") or parent.get("title")])[0]
            output["protocol_version"] = 2
            output["source_facts"] = [{"id": "fixture-fact", "quote": quote}]
            if "suggestions" in output:
                rows = [output["suggestions"]["acceptance_criteria"]]
                output["suggestions"]["execution_constraints"] = {"value": "E2E 待确认范围", "certainty": "assumption", "reason": "固定待确认建议，用于审阅边界测试"}
                field = "value"
            else:
                rows = output.get("requirements", output.get("items", []))
                field = "acceptance_criteria"
            for row in rows:
                value = row.pop(field, "验证输入所述行为。")
                row["criteria"] = [{"text": text, "fact_ids": ["fixture-fact"], "certainty": "fact", "reason": "E2E contract fixture, not semantic quality evidence"} for text in ([value] if isinstance(value, str) else value)]
        return json.dumps(output, ensure_ascii=False)

    async def stream_completion(self, messages: list[dict[str, str]], **kwargs) -> AsyncGenerator[str, None]:
        yield await self.chat_completion(messages, **kwargs)
