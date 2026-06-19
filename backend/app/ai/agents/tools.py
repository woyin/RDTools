"""Agent tool registry.

Each tool wraps an existing :class:`app.ai.service.AIService` capability so the
agent can invoke it through a uniform (name / description / JSON-schema args /
async callable) interface. Reusing the AIService layer (the same layer the MCP
server tools already call) keeps a single source of truth for AI business logic
and avoids inter-process MCP round-trips during an agent loop.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.ai.service import AIService


@dataclass
class AgentTool:
    """A single capability the agent can call."""

    name: str
    description: str
    # JSON-schema (OpenAI function-calling style) describing the arguments.
    parameters: dict[str, Any]
    # Callable taking the AIService instance plus resolved kwargs.
    run: Callable[[AIService, dict[str, Any]], Awaitable[Any]]
    # Whether invoking this tool is "side-effecting" and should be audited /
    # surfaced for human review. Read-only analysis tools are non-mutating.
    mutating: bool = False
    # Mutating tools require explicit human approval before execution.
    requires_approval: bool = False


def _wrap_json(result: Any) -> str:
    """Normalize tool output to a compact JSON string for the agent transcript."""
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False, default=str)


# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------

_clarify = AgentTool(
    name="clarify_requirement",
    description=(
        "分析一段需求文本，找出模糊、不完整或歧义之处，并给出澄清建议。"
        "只读分析，不会修改任何数据。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "requirement_text": {
                "type": "string",
                "description": "待澄清的需求描述文本",
            }
        },
        "required": ["requirement_text"],
    },
    run=lambda svc, args: svc.clarify_requirement(args["requirement_text"]),
)

_split = AgentTool(
    name="split_requirement",
    description=(
        "将一个较大的需求拆分为更小、可交付的子需求/工作项。返回拆分结构。"
        "只读分析。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "requirement_text": {"type": "string", "description": "原始需求文本"},
            "requirement_type": {
                "type": "string",
                "description": "需求类型，如 feature/bug/enhancement",
            },
        },
        "required": ["requirement_text"],
    },
    run=lambda svc, args: svc.split_requirement(
        args["requirement_text"], args.get("requirement_type", "feature")
    ),
)

_analyze = AgentTool(
    name="analyze_requirement",
    description=(
        "从完整性/一致性/可测性/可行性等多维度评估需求质量。只读分析。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "需求文本"},
            "analysis_types": {
                "type": "array",
                "items": {"type": "string"},
                "description": "可选：指定评估维度",
            },
        },
        "required": ["text"],
    },
    run=lambda svc, args: svc.analyze_requirement(
        args["text"], args.get("analysis_types")
    ),
)

_decompose = AgentTool(
    name="decompose_requirement",
    description="将需求分解为更小交付物（水平或垂直拆分）。只读分析。",
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "需求文本"},
            "strategy": {
                "type": "string",
                "enum": ["horizontal", "vertical"],
                "description": "拆分策略",
            },
        },
        "required": ["text"],
    },
    run=lambda svc, args: svc.decompose_requirement(
        args["text"], args.get("strategy", "horizontal")
    ),
)

_generate_test_cases = AgentTool(
    name="generate_test_cases",
    description=(
        "根据需求文本生成测试用例。只读分析（用例需人工确认后才会落库）。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "requirement_text": {"type": "string", "description": "需求文本"},
            "test_type": {
                "type": "string",
                "description": "测试类型，如 functional/boundary",
            },
        },
        "required": ["requirement_text"],
    },
    run=lambda svc, args: svc.generate_test_cases(
        args["requirement_text"], args.get("test_type", "functional")
    ),
)

_generate_test_plan = AgentTool(
    name="generate_test_plan",
    description="根据需求/特性描述生成测试计划。只读分析。",
    parameters={
        "type": "object",
        "properties": {"text": {"type": "string", "description": "特性描述"}},
        "required": ["text"],
    },
    run=lambda svc, args: svc.generate_test_plan(args["text"]),
)

_acceptance_checklist = AgentTool(
    name="generate_acceptance_checklist",
    description="为需求生成验收检查清单。只读分析。",
    parameters={
        "type": "object",
        "properties": {"text": {"type": "string", "description": "需求文本"}},
        "required": ["text"],
    },
    run=lambda svc, args: svc.generate_acceptance_checklist(args["text"]),
)

_estimate_effort = AgentTool(
    name="estimate_effort",
    description="估算需求/工作项的工作量。只读分析。",
    parameters={
        "type": "object",
        "properties": {"text": {"type": "string", "description": "工作项描述"}},
        "required": ["text"],
    },
    run=lambda svc, args: svc.estimate_effort(args["text"]),
)

_detect_risks = AgentTool(
    name="detect_risks",
    description="基于项目上下文识别潜在风险。只读分析。",
    parameters={
        "type": "object",
        "properties": {
            "context": {
                "type": "string",
                "description": "项目上下文 JSON 字符串",
            }
        },
        "required": ["context"],
    },
    run=lambda svc, args: svc.detect_risks(args["context"]),
)


AGENT_TOOLS: list[AgentTool] = [
    _clarify,
    _split,
    _analyze,
    _decompose,
    _generate_test_cases,
    _generate_test_plan,
    _acceptance_checklist,
    _estimate_effort,
    _detect_risks,
]

_TOOL_MAP: dict[str, AgentTool] = {t.name: t for t in AGENT_TOOLS}


def get_tool(name: str) -> AgentTool | None:
    """Look up a registered tool by name."""
    return _TOOL_MAP.get(name)


def tools_as_openai_functions() -> list[dict[str, Any]]:
    """Render the registry as OpenAI-style function-calling specs."""
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters,
            },
        }
        for t in AGENT_TOOLS
    ]


async def call_tool(
    tool: AgentTool, service: AIService, arguments: dict[str, Any]
) -> str:
    """Execute a tool and return a JSON-string observation for the transcript."""
    result = await tool.run(service, arguments)
    return _wrap_json(result)
