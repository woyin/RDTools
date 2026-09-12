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
from dataclasses import dataclass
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



# ---------------------------------------------------------------------------
# Mutating tools (require approval)
# ---------------------------------------------------------------------------

_create_work_item = AgentTool(
    name="create_work_item",
    description=(
        "在项目中创建一个新的工作项。此操作会修改数据库，需要人工审批。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "工作项标题"},
            "project_id": {"type": "string", "description": "项目 UUID"},
            "description": {"type": "string", "description": "工作项描述"},
            "item_type": {
                "type": "string",
                "enum": ["requirement", "bug", "task", "change", "idea", "decision_follow_up", "technical_debt"],
                "description": "工作项类型",
            },
            "priority": {
                "type": "string",
                "enum": ["critical", "high", "medium", "low"],
                "description": "优先级",
            },
        },
        "required": ["title", "project_id"],
    },
    run=lambda svc, args: svc.create_work_item(
        title=args["title"],
        project_id=args["project_id"],
        description=args.get("description", ""),
        item_type=args.get("item_type", "task"),
        priority=args.get("priority", "medium"),
    ),
    mutating=True,
    requires_approval=True,
)

_assign_work_item = AgentTool(
    name="assign_work_item",
    description=(
        "将工作项分配给指定用户。此操作会修改数据库，需要人工审批。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "work_item_id": {"type": "string", "description": "工作项 UUID"},
            "assignee_id": {"type": "string", "description": "负责人用户 UUID"},
            "expected_revision": {
                "type": "integer",
                "description": "读取时看到的版本号；提供后在并发更新时返回冲突而不是覆盖",
            },
        },
        "required": ["work_item_id", "assignee_id"],
    },
    run=lambda svc, args: svc.assign_work_item(
        work_item_id=args["work_item_id"],
        assignee_id=args["assignee_id"],
        expected_revision=args.get("expected_revision"),
    ),
    mutating=True,
    requires_approval=True,
)

_update_status = AgentTool(
    name="update_work_item_status",
    description=(
        "更新工作项的状态。此操作会修改数据库，需要人工审批。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "work_item_id": {"type": "string", "description": "工作项 UUID"},
            "new_status": {
                "type": "string",
                "enum": ["needs_triage", "needs_review", "ready_for_planning", "in_progress", "needs_validation", "done", "closed"],
                "description": "目标状态",
            },
            "expected_revision": {
                "type": "integer",
                "description": "读取时看到的版本号；提供后在并发更新时返回冲突而不是覆盖",
            },
        },
        "required": ["work_item_id", "new_status"],
    },
    run=lambda svc, args: svc.update_work_item_status(
        work_item_id=args["work_item_id"],
        new_status=args["new_status"],
        expected_revision=args.get("expected_revision"),
    ),
    mutating=True,
    requires_approval=True,
)

_create_test_case = AgentTool(
    name="create_test_case",
    description=(
        "在项目中创建测试用例。此操作会修改数据库，需要人工审批。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "string", "description": "项目 UUID"},
            "title": {"type": "string", "description": "测试用例标题"},
            "requirement_id": {"type": "string", "description": "关联需求 UUID（可选）"},
            "description": {"type": "string", "description": "描述"},
            "steps": {"type": "string", "description": "测试步骤"},
            "expected_result": {"type": "string", "description": "预期结果"},
        },
        "required": ["project_id", "title"],
    },
    run=lambda svc, args: svc.create_test_case(
        project_id=args["project_id"],
        title=args["title"],
        requirement_id=args.get("requirement_id"),
        description=args.get("description", ""),
        steps=args.get("steps", ""),
        expected_result=args.get("expected_result", ""),
    ),
    mutating=True,
    requires_approval=True,
)


# ---------------------------------------------------------------------------
# Advanced analysis tools (read-only)
# ---------------------------------------------------------------------------

_plan_sprint = AgentTool(
    name="plan_sprint",
    description=(
        "AI 驱动的 Sprint 规划：分析 Backlog 和团队容量，推荐 Sprint 计划。"
        "只读分析，输出推荐的 Sprint 内容。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_context": {"type": "string", "description": "项目上下文 JSON"},
            "sprint_goal": {"type": "string", "description": "Sprint 目标（可选）"},
            "capacity_hours": {"type": "number", "description": "团队可用工时（小时）"},
        },
        "required": ["project_context"],
    },
    run=lambda svc, args: svc.plan_sprint(
        project_context_json=args["project_context"],
        sprint_goal=args.get("sprint_goal", ""),
        capacity_hours=args.get("capacity_hours", 0),
    ),
)

_extract_meeting_actions = AgentTool(
    name="extract_meeting_actions",
    description=(
        "从会议纪要中提取行动项。只读分析，返回行动项列表。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "meeting_notes": {"type": "string", "description": "会议纪要文本"},
        },
        "required": ["meeting_notes"],
    },
    run=lambda svc, args: svc.extract_meeting_actions(
        notes=args["meeting_notes"],
    ),
)

_suggest_automations = AgentTool(
    name="suggest_automation_rules",
    description=(
        "分析项目模式并建议新的自动化规则。只读分析。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_context": {"type": "string", "description": "项目上下文 JSON"},
            "existing_rules": {"type": "string", "description": "现有规则 JSON（可选）"},
        },
        "required": ["project_context"],
    },
    run=lambda svc, args: svc.suggest_automation_rules(
        ctx_json=args["project_context"],
        existing_json=args.get("existing_rules", "[]"),
    ),
)

_link_code = AgentTool(
    name="link_code_to_requirements",
    description=(
        "分析代码 diff 并推断关联的需求。只读分析。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "diff": {"type": "string", "description": "代码 Diff"},
            "commit_message": {"type": "string", "description": "Commit Message（可选）"},
            "requirements": {"type": "string", "description": "需求列表 JSON（可选）"},
        },
        "required": ["diff"],
    },
    run=lambda svc, args: svc.link_code_to_requirements(
        diff=args["diff"],
        commit_message=args.get("commit_message", ""),
        requirements_json=args.get("requirements", "[]"),
    ),
)

def _load_code_read_tools() -> list[AgentTool]:
    # Late import: code_tools.py imports AgentTool from this module.
    from app.ai.agents.code_tools import CODE_READ_TOOLS
    return CODE_READ_TOOLS


_CODE_READ_TOOLS: list[AgentTool] = _load_code_read_tools()


def _load_drive_coding_agent() -> AgentTool:
    # Late import: drive_coding_agent imports from this module indirectly.
    from app.ai.agents.drive_coding_agent import drive_coding_agent
    return drive_coding_agent


_DRIVE_TOOL: AgentTool = _load_drive_coding_agent()


def _load_open_pr() -> AgentTool:
    from app.ai.agents.open_pr import open_pr
    return open_pr


_OPEN_PR_TOOL: AgentTool = _load_open_pr()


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
    _create_work_item,
    _assign_work_item,
    _update_status,
    _create_test_case,
    _plan_sprint,
    _extract_meeting_actions,
    _suggest_automations,
    _link_code,
    # Code read primitives (ADR-0001, Branch A) — read-only, run on sandbox.
    *_CODE_READ_TOOLS,
    # drive_coding_agent — coarse write/execute tool, delegates to ACP coding
    # agent inside the sandbox. NOT approval-gated; open_pr is the gate.
    _DRIVE_TOOL,
    # open_pr — the single approval gate. Converts sandbox changes into a PR.
    _OPEN_PR_TOOL,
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
