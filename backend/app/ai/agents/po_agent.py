"""PO Agent: requirement clarification and executable DoD generation (A10, R26).

Turns fuzzy intent into reviewable structure: clarification questions for the
ambiguities, candidate Given-When-Then specs for the DoD, and edge cases the
implementation must cover. Output is a DRAFT — humans confirm before the
work item's specs change.

R6-F01: there is no deterministic/example substitution. When the model errors,
times out, answers empty, or returns unusable JSON, the caller gets an explicit
error code and the original input stays untouched — never a template draft.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from app.ai.providers.base import (
    AIEmptyResponseError,
    AIInvalidResponseError,
)
from app.ai.status import AiNotConfiguredError
from app.core.observability.logging import get_logger
from app.work_items.specs import parse_gwt_text

logger = get_logger("app.ai.agents.po_agent")

#: Error code for a model answer that is present but not a usable PO draft.
INVALID_PO_RESPONSE_CODE = "ai_invalid_po_response"

_WORK_ITEM_TYPES = {
    "requirement", "bug", "change", "task", "idea",
    "decision_follow_up", "technical_debt",
}
_PRIORITIES = {"critical", "high", "medium", "low"}
_ASSERTION_TYPES = {
    "unit_test", "api_contract", "regex_output", "manual_observation",
}


def _string_list(value: object) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    return []


def _string_value(value: object, fallback: str) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else fallback


@dataclass(slots=True)
class PODraft:
    """Structured PO review draft (never auto-applied)."""

    title: str = ""
    description: str = ""
    work_item_type: str = "task"
    priority: str = "medium"
    acceptance_criteria: str | None = None
    intent_summary: str = ""
    clarification_questions: list[str] = field(default_factory=list)
    scope: list[str] = field(default_factory=list)
    non_goals: list[str] = field(default_factory=list)
    executable_specs: list[dict] = field(default_factory=list)
    edge_cases: list[str] = field(default_factory=list)
    mode: str = "llm"  # always the model; no template substitution (R6-F01)

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "description": self.description,
            "type": self.work_item_type,
            "priority": self.priority,
            "acceptance_criteria": self.acceptance_criteria,
            "intent_summary": self.intent_summary,
            "clarification_questions": self.clarification_questions,
            "scope": self.scope,
            "non_goals": self.non_goals,
            "executable_specs": self.executable_specs,
            "edge_cases": self.edge_cases,
            "mode": self.mode,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


_LLM_PROMPT = """你是资深产品负责人。分析以下需求文本，输出 JSON（不要多余文字），
字段：
- title: 简短事项标题
- description: 原始需求或整理后的描述
- type: requirement | bug | change | task | idea | decision_follow_up | technical_debt
- priority: critical | high | medium | low
- acceptance_criteria: 可读的初始验收说明
- clarification_questions: 字符串数组，针对模糊点提问
- intent_summary: 一句话总结用户意图
- scope: 用户明确要求的范围数组；没有依据时返回空数组
- non_goals: 用户明确排除的范围数组；没有依据时返回空数组
- executable_specs: 数组，每项 {{given_clause, when_clause, then_clause, assertion_type}}
  assertion_type 取值 unit_test | api_contract | regex_output | manual_observation
- edge_cases: 字符串数组，必须覆盖的边界情况

保持精简：description 不复述全文，验收和范围只列原文明确要求；问题及边界各至多三项，executable_specs 恰好三项。不要新增原文没有的权限、禁止或例外规则。

需求文本：
{requirement_text}
"""


def _normalized_item_type(value: object) -> str:
    """Map an unknown work-item type to the safe ``task`` default."""
    item_type = str(value or "task")
    return item_type if item_type in _WORK_ITEM_TYPES else "task"


def _normalized_priority(value: object) -> str:
    """Map an unknown priority to the safe ``medium`` default."""
    priority = str(value or "medium")
    return priority if priority in _PRIORITIES else "medium"


def _load_payload(raw: str) -> dict[str, Any]:
    """Decode the model's JSON object, or raise the explicit contract error."""
    try:
        data = json.loads(_extract_json(raw))
    except (ValueError, TypeError) as exc:
        raise AIInvalidResponseError(
            INVALID_PO_RESPONSE_CODE,
            "上游 AI 返回的内容不是合法 JSON，未生成草稿；原始输入已保留，请重试。",
        ) from exc
    if not isinstance(data, dict):
        raise AIInvalidResponseError(
            INVALID_PO_RESPONSE_CODE,
            "上游 AI 返回的 JSON 不是对象，未生成草稿；原始输入已保留，请重试。",
        )
    return data


def _build_draft(data: dict[str, Any], requirement_text: str) -> PODraft:
    """Turn a validated payload into the PO draft without inventing text."""
    acceptance = data.get("acceptance_criteria")
    return PODraft(
        title=_string_value(data.get("title"), requirement_text.strip()[:200]),
        description=_string_value(data.get("description"), requirement_text),
        work_item_type=_normalized_item_type(data.get("type")),
        priority=_normalized_priority(data.get("priority")),
        acceptance_criteria=(
            _string_value(acceptance, "") if isinstance(acceptance, str) else None
        ),
        intent_summary=_string_value(
            data.get("intent_summary"), requirement_text.strip() or "待澄清需求"
        ),
        clarification_questions=_string_list(data.get("clarification_questions")),
        scope=_string_list(data.get("scope")),
        non_goals=_string_list(data.get("non_goals")),
        edge_cases=_string_list(data.get("edge_cases")),
        mode="llm",
    )


def _spec_entry(spec: object) -> dict[str, Any] | None:
    """Convert one raw executable spec, or ``None`` when it is unusable."""
    if not isinstance(spec, dict):
        return None
    clauses = parse_gwt_text(str(spec.get("text", "")))
    given = spec.get("given_clause") or clauses["given_clause"]
    when = spec.get("when_clause") or clauses["when_clause"]
    then = spec.get("then_clause") or clauses["then_clause"]
    if not all(isinstance(part, str) and part.strip() for part in (given, when, then)):
        return None
    assertion_type = spec.get("assertion_type", "manual_observation")
    return {
        "given_clause": given,
        "when_clause": when,
        "then_clause": then,
        "assertion_type": (
            assertion_type if assertion_type in _ASSERTION_TYPES else "manual_observation"
        ),
        # PO proposals remain human-reviewed until a trusted
        # version-bound execution receipt verifies them.
        "auto_verifiable": False,
        "verification_method": "manual",
        "origin": "llm",
    }


def _require_complete_draft(draft: PODraft) -> None:
    """R6-F01: refuse a short answer instead of padding it from a template."""
    if len(draft.executable_specs) < 3:
        raise AIInvalidResponseError(
            INVALID_PO_RESPONSE_CODE,
            "上游 AI 返回的验收规格少于 3 条，未生成草稿；原始输入已保留，请重试。",
        )
    if not draft.clarification_questions:
        raise AIInvalidResponseError(
            INVALID_PO_RESPONSE_CODE,
            "上游 AI 未返回澄清问题，未生成草稿；原始输入已保留，请重试。",
        )
    if not draft.edge_cases:
        raise AIInvalidResponseError(
            INVALID_PO_RESPONSE_CODE,
            "上游 AI 未返回边界情况，未生成草稿；原始输入已保留，请重试。",
        )


async def analyze_requirement(
    requirement_text: str,
    *,
    provider=None,
) -> PODraft:
    """Analyze fuzzy intent with the model; never substitute a template.

    R6-F01: every failure path is explicit. A missing provider raises
    ``AiNotConfiguredError`` (503), an empty answer raises
    ``AIEmptyResponseError`` (502), an unusable payload raises
    ``AIInvalidResponseError`` (502 ``ai_invalid_po_response``), and any
    upstream exception propagates instead of being swallowed into a
    heuristic draft. The caller keeps the original ``requirement_text``.
    """
    if provider is None:
        raise AiNotConfiguredError(
            "PO 草稿生成需要可用的 AI 模型；未配置时不生成模板草稿，原始输入保留。"
        )
    raw = await provider.chat_completion(
        [{"role": "user", "content": _LLM_PROMPT.format(requirement_text=requirement_text)}],
        # Routed models (e.g. deepseek via gateway aliases) may spend reasoning
        # tokens from this budget before emitting content; 1800 (tuned for
        # glm-5.3-flash) truncated them to empty/unparseable JSON.
        max_tokens=4096,
        reasoning_effort="low",
    )
    if not isinstance(raw, str) or not raw.strip():
        raise AIEmptyResponseError("AI provider returned an empty response")
    data = _load_payload(raw)
    draft = _build_draft(data, requirement_text)
    raw_specs = data.get("executable_specs")
    for spec in raw_specs if isinstance(raw_specs, list) else []:
        entry = _spec_entry(spec)
        if entry is not None:
            draft.executable_specs.append(entry)
    _require_complete_draft(draft)
    return draft


def _extract_json(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1:
        return text[start : end + 1]
    return text
