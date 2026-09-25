"""Delivery evidence MCP tools (M05, R23).

Lets external agents (Cursor / Claude Code / Pi) pull the machine-executable
task brief of a work item and push back change evidence that lands in the
immutable DeliveryArtifact store with a pending-review marker.
"""

import json
import uuid

from fastapi import HTTPException

from app.delivery.artifacts import store_artifact
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal, get_visible_work_item
from app.work_items.specs import list_specs_for_work_item, summarize_verification
from mcp_server.server import mcp
from mcp_server.session import get_current_user, get_db_session
from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy


def _format_brief(item: WorkItem, specs: list, summary: dict) -> str:
    payload = {
        "work_item": {
            "id": str(item.id),
            "title": item.title,
            "status": item.status,
            "description": item.description,
            "project_id": str(item.project_id),
            "acceptance_criteria": item.acceptance_criteria,
        },
        "executable_specs": [
            {
                "rule_id": str(s.rule_id),
                "given": s.given_clause,
                "when": s.when_clause,
                "then": s.then_clause,
                "assertion_type": s.assertion_type,
                "auto_verifiable": s.auto_verifiable,
                "status": s.status,
            }
            for s in specs
        ],
        "dod_summary": summary,
    }
    return json.dumps({"ok": True, "task_brief": payload}, ensure_ascii=False)


@mcp.tool()
async def get_executable_task_brief(work_item_id: str) -> str:
    """获取工作项的可执行任务简报：结构化验收标准（Given-When-Then 机读
    规约）、事项描述与 DoD 汇总。用于外部 Agent 在 IDE 中拉取任务要求。

    Args:
        work_item_id: 工作项 UUID
    """
    user = get_current_user()
    if user is None:
        from mcp_server.tools._helpers import format_error

        return format_error("未认证：缺少调用身份")

    async with get_db_session() as db:
        try:
            item = await get_visible_work_item(
                db, WorkItemPrincipal.from_request(user), uuid.UUID(work_item_id)
            )
        except HTTPException as exc:
            from mcp_server.tools._helpers import format_error

            return format_error(str(exc.detail), "work_item_id", work_item_id)
        specs = await list_specs_for_work_item(db, item.id)
        return _format_brief(item, specs, summarize_verification(specs))


@mcp.tool()
async def emit_delivery_evidence(
    work_item_id: str,
    diff_content: str,
    commit_hash: str,
    test_summary: str = "",
    base_revision: str | None = None,
) -> str:
    """回传编码变更证据：保存为不可篡改交付物并挂载待审阅标记，供人类在
    审阅台（Review Deck）中决策。跨项目越权会被拒绝。

    Args:
        work_item_id: 工作项 UUID
        diff_content: 完整 git diff 文本
        commit_hash: 变更所在提交 SHA
        test_summary: 测试执行结果摘要（可选）
        base_revision: 基线提交 SHA（可选）
    """
    user = get_current_user()
    if user is None:
        from mcp_server.tools._helpers import format_error

        return format_error("未认证：缺少调用身份")

    async with get_db_session() as db:
        try:
            item = await get_visible_work_item(
                db, WorkItemPrincipal.from_request(user), uuid.UUID(work_item_id)
            )
        except HTTPException as exc:
            from mcp_server.tools._helpers import format_error

            return format_error(str(exc.detail), "work_item_id", work_item_id)

        artifact = await store_artifact(
            db,
            WorkItemPrincipal.from_request(user),
            project_id=item.project_id,
            content=diff_content.encode("utf-8"),
            kind="change_snapshot",
            base_revision=base_revision,
            head_revision=commit_hash,
            manifest={
                "work_item_id": str(item.id),
                "test_summary": test_summary,
                "review_state": "pending_review",
                "source": "mcp",
            },
        )
        await db.commit()
        return json.dumps(
            {
                "ok": True,
                "artifact": {
                    "id": str(artifact.id),
                    "sha256": artifact.sha256,
                    "head_revision": artifact.head_revision,
                    "size_bytes": artifact.size_bytes,
                    "review_state": "pending_review",
                },
            },
            ensure_ascii=False,
        )


_register_policy("get_executable_task_brief", _ToolPolicy(
    resource="work_items", action="view", project_source="object",
    model=WorkItem, object_id_argument="work_item_id"))
_register_policy("emit_delivery_evidence", _ToolPolicy(
    resource="code_agent", action="create", project_source="object",
    model=WorkItem, object_id_argument="work_item_id"))
