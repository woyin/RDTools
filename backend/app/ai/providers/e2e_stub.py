"""Deterministic AI provider for browser/E2E tests ONLY (O01).

Activated exclusively by ``ai.stub_responses=true`` in a TEST configuration.
The production safety validator refuses this flag in production, so a real
deployment can never answer model calls with canned responses.
"""

from __future__ import annotations

import json
import re
from typing import AsyncGenerator

from app.ai.providers.base import AIInvalidResponseError, AIProvider

#: PO draft prompt marker (see app/ai/agents/po_agent.py::_LLM_PROMPT).
_PO_MARKER = "资深产品负责人"
_PO_STUB = {
    "title": "E2E PO 草稿",
    "description": "来自固定响应",
    "type": "task",
    "priority": "medium",
    "acceptance_criteria": "用户确认后采纳",
    "intent_summary": "E2E 固定 PO 意图摘要",
    "clarification_questions": ["这个需求的预期用户是谁？"],
    "scope": ["E2E 固定范围"],
    "non_goals": ["不做自动发布"],
    "executable_specs": [
        {
            "given_clause": "用户已登录",
            "when_clause": "提交需求",
            "then_clause": "草稿保存成功",
            "assertion_type": "api_contract",
        },
        {
            "given_clause": "输入内容为空",
            "when_clause": "提交需求",
            "then_clause": "返回明确的校验错误",
            "assertion_type": "manual_observation",
        },
        {
            "given_clause": "用户没有项目权限",
            "when_clause": "提交需求",
            "then_clause": "返回权限错误且不泄露数据存在性",
            "assertion_type": "manual_observation",
        },
    ],
    "edge_cases": ["超长文本", "并发提交"],
}

# Fixed contract-shaped responses per prompt substring; the generic fallback
# keeps every other AI feature deterministically "successful but empty".
_FIXED = {
    _PO_MARKER: json.dumps(_PO_STUB, ensure_ascii=False),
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


def _section(prompt: str, marker: str) -> list[dict]:
    """Parse the JSON array that follows ``marker`` in a triage prompt."""
    _, sep, tail = prompt.partition(marker)
    if not sep:
        return []
    match = re.match(r"\s*(\[.*?\])", tail, re.DOTALL)
    if match is None:
        return []
    try:
        rows = json.loads(match.group(1))
    except json.JSONDecodeError:
        return []
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _fixed_for(prompt: str, source_parent: dict | None = None) -> str:
    if _PO_MARKER in prompt:
        # PO draft: a complete answer (3 structured specs, questions and edge
        # cases) because an incomplete one is now rejected explicitly (R6-F01).
        return json.dumps(_PO_STUB, ensure_ascii=False)
    if "对 6 个字段给出可解释的建议" in prompt:
        # Six-field triage stub: the prompt carries the real project members and
        # candidate components/labels/parents, so recommend the first of each.
        # A candidate list that is empty yields no suggestion for that field,
        # which is what makes "no candidate = disabled and never submitted"
        # observable in the browser (R6-T03).
        member = _section(prompt, "团队成员：")
        recommendations = (
            [{
                "user_id": member[0]["user_id"],
                "name": member[0].get("name", ""),
                "score": 90,
                "reason": "E2E stub 固定建议。",
            }]
            if member
            else []
        )
        components = _section(prompt, "项目已有组件：")
        labels = _section(prompt, "项目已有标签：")
        parents = _section(prompt, "可选父级事项：")
        return json.dumps(
            {
                "recommendations": recommendations,
                "best_match": recommendations[0]["user_id"] if recommendations else None,
                "suggested_type": "task",
                "type_reason": "E2E stub 固定建议。",
                "suggested_priority": "medium",
                "priority_reason": "E2E stub 固定建议。",
                "suggested_component_id": components[0]["id"] if components else None,
                "component_reason": "E2E stub 固定建议。" if components else "",
                "suggested_label_ids": [labels[0]["id"]] if labels else [],
                "label_reason": "E2E stub 固定建议。" if labels else "",
                "suggested_parent_id": parents[0]["id"] if parents else None,
                "parent_reason": "E2E stub 固定建议。" if parents else "",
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
    # R6-F01: the stub has no canned answer for this prompt. Returning a
    # {"raw_response": ...} shape would fabricate a result; fail explicitly so
    # the E2E suite surfaces the missing fixture instead.
    raise AIInvalidResponseError(
        "ai_invalid_e2e_stub_response",
        "E2E stub 没有为该请求准备固定响应，未生成结果。",
    )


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
