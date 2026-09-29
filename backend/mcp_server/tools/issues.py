"""问题（Issue）MCP 工具 —— JR-M06 后已并入事项（缺陷 = type=bug）。

Issue 自 JR-M05/JR-M06 起合并为 work item（type=bug）。工具名保留以
兼容已注册的策略与客户端，但全部返回明确的迁移提示，不再访问数据。
"""

from mcp_server.server import mcp

_GONE = (
    "问题已并入事项（JR-M06）：缺陷现在就是 type=bug 的工作事项，"
    "请改用 work_items 工具查询与创建；原 issue ID 可通过 legacy_id_map "
    "映射到对应事项，历史 issue_key 仍可通过工作事项 key 解析。"
)


@mcp.tool()
async def list_issues(
    project_id: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    severity: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出问题（已并入事项，返回迁移提示）。

    Args:
        project_id: 项目 UUID（可选，已忽略）
        status: 问题状态（可选，已忽略）
        priority: 优先级（可选，已忽略）
        severity: 严重程度（可选，已忽略）
        page: 页码（可选，已忽略）
        page_size: 每页数量（可选，已忽略）
    """
    return _GONE


@mcp.tool()
async def get_issue(issue_id: str) -> str:
    """根据 ID 获取单个问题（已并入事项，返回迁移提示）。

    Args:
        issue_id: 问题 UUID
    """
    return _GONE


@mcp.tool()
async def create_issue(
    summary: str,
    project_id: str,
    issue_type: str = "task",
    priority: str = "medium",
    severity: str | None = None,
    description: str | None = None,
    assignee_id: str | None = None,
) -> str:
    """创建问题（已停用：请改用 create_work_item 并设置 type=bug）。

    Args:
        summary: 问题摘要（已忽略）
        project_id: 所属项目 UUID（已忽略）
        issue_type: 问题类型（已忽略）
        priority: 优先级（已忽略）
        severity: 严重程度（已忽略）
        description: 详细描述（已忽略）
        assignee_id: 指派人员 UUID（已忽略）
    """
    return _GONE


@mcp.tool()
async def update_issue(
    issue_id: str,
    summary: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    severity: str | None = None,
) -> str:
    """更新问题字段（已并入事项，返回迁移提示）。

    Args:
        issue_id: 问题 UUID（已忽略）
        summary: 新摘要（已忽略）
        description: 新描述（已忽略）
        status: 新状态（已忽略）
        priority: 新优先级（已忽略）
        severity: 新严重程度（已忽略）
    """
    return _GONE


@mcp.tool()
async def delete_issue(issue_id: str) -> str:
    """删除指定问题（已并入事项，返回迁移提示）。

    Args:
        issue_id: 问题 UUID（已忽略）
    """
    return _GONE

# --- A31: authorization registrations (A31 closure: no unregistered tools) ----

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

# JR-M06: issues live on work items (type=bug); the tools above no longer
# touch objects, so the policies degrade to plain permission checks.
_register_policy("list_issues", _ToolPolicy(
    resource="issues", action="view", collection=True))
_register_policy("get_issue", _ToolPolicy(
    resource="issues", action="view"))
_register_policy("create_issue", _ToolPolicy(
    resource="issues", action="create", project_source="argument"))
_register_policy("update_issue", _ToolPolicy(
    resource="issues", action="edit"))
_register_policy("delete_issue", _ToolPolicy(
    resource="issues", action="delete"))
