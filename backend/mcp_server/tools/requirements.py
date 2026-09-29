"""需求（Requirement）MCP 工具 —— JR-M08 后已并入事项。

需求自 JR-M08 起合并为 work item（requirement_kind 非空）。工具名保留以
兼容已注册的策略与客户端，但全部返回明确的迁移提示，不再访问数据。
"""

from mcp_server.server import mcp

_GONE = (
    "需求已并入事项（JR-M08）：请改用 work_items 工具查询 requirement_kind "
    "非空的事项；原需求 ID 可通过 legacy_id_map 映射到对应事项。"
)


@mcp.tool()
async def list_requirements(
    project_id: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    requirement_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出需求（已并入事项，返回迁移提示）。

    Args:
        project_id: 项目 UUID（可选，已忽略）
        status: 需求状态（可选，已忽略）
        priority: 优先级（可选，已忽略）
        requirement_type: 需求类型（可选，已忽略）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    return _GONE


@mcp.tool()
async def get_requirement(requirement_id: str) -> str:
    """根据 ID 获取单个需求（已并入事项，返回迁移提示）。

    Args:
        requirement_id: 需求 UUID
    """
    return _GONE


@mcp.tool()
async def create_requirement(
    title: str,
    project_id: str,
    requirement_type: str = "functional",
    priority: str = "medium",
    description: str | None = None,
    acceptance_criteria: str | None = None,
) -> str:
    """创建需求（已停用：请改用 create_work_item 并设置 requirement_kind）。

    Args:
        title: 需求标题
        project_id: 所属项目 UUID
        requirement_type: 需求类型（已忽略）
        priority: 优先级（已忽略）
        description: 详细描述（已忽略）
        acceptance_criteria: 验收标准（已忽略）
    """
    return _GONE


@mcp.tool()
async def update_requirement(
    requirement_id: str,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
) -> str:
    """更新需求字段（已并入事项，返回迁移提示）。

    Args:
        requirement_id: 需求 UUID
        title: 新标题（已忽略）
        description: 新描述（已忽略）
        status: 新状态（已忽略）
        priority: 新优先级（已忽略）
    """
    return _GONE


@mcp.tool()
async def delete_requirement(requirement_id: str) -> str:
    """删除指定需求（已并入事项，返回迁移提示）。

    Args:
        requirement_id: 需求 UUID
    """
    return _GONE

# --- A17: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

# JR-M08: requirements live on work items; the tools above no longer touch
# objects, so the policies degrade to plain permission checks.
_register_policy("list_requirements", _ToolPolicy(
    resource="requirements", action="view", collection=True))
_register_policy("get_requirement", _ToolPolicy(
    resource="requirements", action="view"))
_register_policy("create_requirement", _ToolPolicy(
    resource="requirements", action="create"))
_register_policy("update_requirement", _ToolPolicy(
    resource="requirements", action="edit"))
_register_policy("delete_requirement", _ToolPolicy(
    resource="requirements", action="delete"))
