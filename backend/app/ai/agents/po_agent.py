"""PO Agent: requirement clarification and executable DoD generation (A10, R26).

Turns fuzzy intent into reviewable structure: clarification questions for the
ambiguities, candidate Given-When-Then specs for the DoD, and edge cases the
implementation must cover. Output is a DRAFT — humans confirm before the
work item's specs change. Degrades to a deterministic heuristic template
when no LLM is configured.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from app.ai.providers.base import AIEmptyResponseError
from app.core.observability.logging import get_logger
from app.work_items.specs import parse_gwt_text

logger = get_logger("app.ai.agents.po_agent")

#: Deterministic clarification questions always worth asking of fuzzy input.
_BASE_QUESTIONS = [
    "这个需求的预期用户或调用方是谁？",
    "成功标准是什么？如何验证已完成？",
    "有哪些异常或边界情况需要明确处理？",
]


def _default_title(requirement_text: str) -> str:
    return next(
        (line.strip()[:200] for line in requirement_text.splitlines() if line.strip()),
        "未整理事项",
    )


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
    mode: str = "heuristic"  # heuristic | llm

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


def heuristic_analysis(requirement_text: str) -> PODraft:
    """Deterministic fallback: always yields at least 3 GWT specs and
    boundary questions (A10 acceptance, offline-safe)."""
    text = " ".join((requirement_text or "").split())
    subject = text[:40] if text else "该需求"
    questions = list(_BASE_QUESTIONS)
    if not text:
        questions.insert(0, "需求内容为空：请粘贴原始需求文本或来源摘录。")

    specs = [
        {
            "given_clause": "系统按当前设计正常运行",
            "when_clause": f"针对「{subject}」的正常输入被执行",
            "then_clause": "处理成功且结果符合需求描述",
            "assertion_type": "manual_observation",
            "auto_verifiable": False,
            "verification_method": "manual",
            "origin": "heuristic",
        },
        {
            "given_clause": "输入为空、超长或包含非法字符",
            "when_clause": "上述输入被提交处理",
            "then_clause": "返回明确的校验错误而不是 500",
            "assertion_type": "manual_observation",
            "auto_verifiable": False,
            "verification_method": "manual",
            "origin": "heuristic",
        },
        {
            "given_clause": "调用方没有所需权限",
            "when_clause": "上述调用被发起",
            "then_clause": "返回权限错误且不泄露数据存在性",
            "assertion_type": "manual_observation",
            "auto_verifiable": False,
            "verification_method": "manual",
            "origin": "heuristic",
        },
    ]
    edge_cases = [
        "空输入 / null / 超长字符串",
        "重复提交与并发调用",
        "无权限或跨项目访问",
    ]
    return PODraft(
        title=_default_title(requirement_text),
        description=requirement_text,
        work_item_type="task",
        priority="medium",
        acceptance_criteria="",
        intent_summary=text,
        clarification_questions=questions,
        scope=[],
        non_goals=[],
        executable_specs=specs,
        edge_cases=edge_cases,
        mode="heuristic",
    )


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


async def analyze_requirement(
    requirement_text: str,
    *,
    provider=None,
) -> PODraft:
    """Analyze fuzzy intent. Uses the LLM provider when available, and
    falls back to the deterministic heuristic template otherwise."""
    if provider is None:
        return heuristic_analysis(requirement_text)
    try:
        raw = await provider.chat_completion(
            [{"role": "user", "content": _LLM_PROMPT.format(requirement_text=requirement_text)}],
            max_tokens=1800,
            reasoning_effort="low",
        )
        if not isinstance(raw, str) or not raw.strip():
            raise AIEmptyResponseError("AI provider returned an empty response")
        data = json.loads(_extract_json(raw))
        item_type = str(data.get("type") or "task")
        if item_type not in {
            "requirement", "bug", "change", "task", "idea",
            "decision_follow_up", "technical_debt",
        }:
            item_type = "task"
        priority = str(data.get("priority") or "medium")
        if priority not in {"critical", "high", "medium", "low"}:
            priority = "medium"
        draft = PODraft(
            title=_string_value(data.get("title"), _default_title(requirement_text)),
            description=_string_value(data.get("description"), requirement_text),
            work_item_type=item_type,
            priority=priority,
            acceptance_criteria=(
                _string_value(data.get("acceptance_criteria"), "")
                if isinstance(data.get("acceptance_criteria"), str)
                else None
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
        raw_specs = data.get("executable_specs")
        for spec in raw_specs if isinstance(raw_specs, list) else []:
            if not isinstance(spec, dict):
                continue
            clauses = parse_gwt_text(str(spec.get("text", "")))
            draft.executable_specs.append(
                {
                    "given_clause": spec.get("given_clause") or clauses["given_clause"],
                    "when_clause": spec.get("when_clause") or clauses["when_clause"],
                    "then_clause": spec.get("then_clause") or clauses["then_clause"],
                    "assertion_type": spec.get("assertion_type", "manual_observation"),
                    # PO proposals remain human-reviewed until a trusted
                    # version-bound execution receipt verifies them.
                    "auto_verifiable": False,
                    "verification_method": "manual",
                    "origin": "llm",
                }
            )
        if len(draft.executable_specs) < 3:
            # Acceptance demands at least 3 structured specs; top up from heuristic.
            fallback = heuristic_analysis(requirement_text)
            draft.executable_specs.extend(
                fallback.executable_specs[len(draft.executable_specs):]
            )
            draft.clarification_questions.extend(fallback.clarification_questions)
        return draft
    except AIEmptyResponseError:
        # JR-A02: an empty upstream answer is an explicit upstream failure,
        # not a degradation signal — surface it (502 ai_empty_response)
        # instead of persisting a heuristic draft.
        raise
    except Exception as exc:  # noqa: BLE001 — degrade, never crash intake
        logger.warning(
            "PO agent LLM path failed, using heuristic",
            extra={"error_type": type(exc).__name__},
        )
        return heuristic_analysis(requirement_text)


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
