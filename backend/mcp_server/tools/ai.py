"""AI 辅助分析 MCP 工具。

提供需求分析、排期建议、风险检测、工作量估算和测试用例生成的 AI 能力。
"""

import json

from mcp_server.server import mcp

from app.ai.service import AIService


@mcp.tool()
async def ai_analyze_requirement(text: str) -> str:
    """使用 AI 分析需求文本，从多个维度评估质量。

    Args:
        text: 需求文本内容（必填）
    """
    service = AIService()
    result = await service.analyze_requirement(text)
    return json.dumps(result, ensure_ascii=False, default=str)


@mcp.tool()
async def ai_suggest_schedule(
    project_id: str | None = None,
    items_summary: str = "",
) -> str:
    """使用 AI 根据工作项摘要建议项目排期。

    Args:
        project_id: 项目 UUID（可选，用于上下文）
        items_summary: 工作项摘要 JSON 字符串（必填）
    """
    service = AIService()
    result = await service.suggest_schedule(
        work_items_json=items_summary,
        project_context_json=json.dumps({"project_id": project_id}) if project_id else None,
    )
    return json.dumps(result, ensure_ascii=False, default=str)


@mcp.tool()
async def ai_detect_risks(
    project_id: str | None = None,
    context: str = "",
) -> str:
    """使用 AI 分析项目上下文数据，识别潜在风险。

    Args:
        project_id: 项目 UUID（可选）
        context: 项目上下文 JSON 字符串（必填）
    """
    service = AIService()
    result = await service.detect_risks(
        project_context_json=context,
    )
    return json.dumps(result, ensure_ascii=False, default=str)


@mcp.tool()
async def ai_estimate_effort(item_description: str) -> str:
    """使用 AI 对工作项进行工作量估算。

    Args:
        item_description: 工作项描述文本（必填）
    """
    service = AIService()
    result = await service.estimate_effort(text=item_description)
    return json.dumps(result, ensure_ascii=False, default=str)


@mcp.tool()
async def ai_generate_test_cases(requirement_text: str) -> str:
    """使用 AI 根据需求文本生成测试用例。

    Args:
        requirement_text: 需求文本（必填）
    """
    service = AIService()
    result = await service.generate_test_cases(requirement_text)
    return json.dumps(result, ensure_ascii=False, default=str)


# --- A31: tool authorization registrations -----------------------------------
#
# AI analysis inherits the caller's identity and never grants access by
# argument: these tools take free text only, so no project resolution
# applies; domain reads behind them go through the governed use cases.

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

for _name in ("ai_analyze_requirement", "ai_suggest_schedule", "ai_detect_risks",
              "ai_estimate_effort", "ai_generate_test_cases"):
    _register_policy(_name, _ToolPolicy(
        resource="analytics", action="view", project_source="none"))
