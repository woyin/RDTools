"""Delivery evidence MCP tools (M05, R23).

Lets external agents (Cursor / Claude Code / Pi) pull the machine-executable
task brief of a work item and push back change evidence that lands in the
immutable DeliveryArtifact store with a pending-review marker.
"""

import hashlib
import json
import uuid

from fastapi import HTTPException
from pydantic import ValidationError

from app.delivery.artifacts import store_artifact
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal, get_visible_work_item
from app.work_items.specs import (
    ExecutableSpecSetReplaceRequest,
    ExecutableSpecSetResponse,
    ManualSpecVerificationRequest,
    summarize_verification,
)
from app.work_items.spec_commands import (
    SpecMutationConflict,
    confirm_manual_spec,
    read_executable_specs,
    replace_executable_specs,
)
from app.work_items.status import WorkItemStatusConflict
from mcp_server.server import mcp
from mcp_server.session import get_current_user, get_db_session
from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy


def _format_brief(item: WorkItem, spec_set: ExecutableSpecSetResponse) -> str:
    payload = {
        "work_item": {
            "id": str(item.id),
            "title": item.title,
            "status": item.status,
            "description": item.description,
            "project_id": str(item.project_id) if item.project_id else None,
            "acceptance_criteria": item.acceptance_criteria,
        },
        "work_item_revision": spec_set.work_item_revision,
        "rule_set_hash": spec_set.rule_set_hash,
        "legacy_acceptance_criteria": spec_set.legacy_acceptance_criteria,
        "executable_specs": [
            {
                "rule_id": str(s.rule_id),
                "rule_version": s.rule_version,
                "content_hash": s.content_hash,
                "given": s.given_clause,
                "when": s.when_clause,
                "then": s.then_clause,
                "assertion_type": s.assertion_type,
                "assertion_payload": s.assertion_payload,
                "verification_method": s.verification_method,
                "verification_unavailable_reason": s.verification_unavailable_reason,
                "auto_verifiable": s.auto_verifiable,
                "status": s.status,
            }
            for s in spec_set.specs
        ],
        "dod_summary": summarize_verification(spec_set.specs),
    }
    return json.dumps({"ok": True, "task_brief": payload}, ensure_ascii=False)


def _format_spec_set_result(spec_set: ExecutableSpecSetResponse) -> str:
    return json.dumps(
        {"ok": True, "spec_set": spec_set.model_dump(mode="json")},
        ensure_ascii=False,
    )


def _format_spec_mutation_error(message: str, status_code: int) -> str:
    return json.dumps(
        {"ok": False, "status_code": status_code, "error": message},
        ensure_ascii=False,
    )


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
            spec_set = await read_executable_specs(
                db, WorkItemPrincipal.from_request(user), uuid.UUID(work_item_id)
            )
        except HTTPException as exc:
            from mcp_server.tools._helpers import format_error

            return format_error(str(exc.detail), "work_item_id", work_item_id)
        item = await db.get(WorkItem, spec_set.work_item_id)
        if item is None:
            from mcp_server.tools._helpers import format_error

            return format_error("事项不存在", "work_item_id", work_item_id)
        return _format_brief(item, spec_set)


@mcp.tool()
async def replace_executable_task_specs(
    work_item_id: str,
    expected_work_item_revision: int,
    expected_rule_set_hash: str,
    operation_id: str,
    specs: list[dict],
) -> str:
    """受版本和权限保护地替换事项规约。

    Args:
        work_item_id: 目标事项 UUID。
        expected_work_item_revision: 最近读取到的事项 revision。
        expected_rule_set_hash: 最近读取到的规则集 SHA-256。
        operation_id: 本次逻辑写入的稳定键；重试必须复用。
        specs: 完整替换规则集；字段采用 Given/When/Then、assertion_type、
            assertion_payload、verification_method 和可选 rule_id。

    返回值与 HTTP 规约接口使用相同的 work_item_revision 和 rule_set_hash。
    """
    user = get_current_user()
    if user is None:
        return _format_spec_mutation_error("未认证：缺少调用身份", 401)

    async with get_db_session() as db:
        try:
            request = ExecutableSpecSetReplaceRequest.model_validate({
                "expected_work_item_revision": expected_work_item_revision,
                "expected_rule_set_hash": expected_rule_set_hash,
                "operation_id": operation_id,
                "specs": specs,
            })
            result = await replace_executable_specs(
                db,
                WorkItemPrincipal.from_request(user),
                uuid.UUID(work_item_id),
                request,
                entrypoint="mcp",
            )
            await db.commit()
            return _format_spec_set_result(result)
        except (ValidationError, ValueError) as exc:
            await db.rollback()
            return _format_spec_mutation_error(str(exc), 422)
        except SpecMutationConflict as exc:
            await db.rollback()
            return _format_spec_mutation_error(str(exc), 409)
        except WorkItemStatusConflict:
            await db.rollback()
            return _format_spec_mutation_error("事项或规约版本已更新，请刷新后重试", 409)
        except HTTPException as exc:
            await db.rollback()
            return _format_spec_mutation_error(str(exc.detail), exc.status_code)


@mcp.tool()
async def confirm_manual_executable_spec(
    work_item_id: str,
    rule_id: str,
    expected_work_item_revision: int,
    expected_rule_set_hash: str,
    operation_id: str,
    passed: bool,
) -> str:
    """由有权限的人工审阅者确认一条 manual 规约。

    Args:
        work_item_id: 目标事项 UUID。
        rule_id: 要确认的稳定规则 UUID。
        expected_work_item_revision: 最近读取到的事项 revision。
        expected_rule_set_hash: 最近读取到的规则集 SHA-256。
        operation_id: 本次确认的稳定键；重试必须复用。
        passed: 人工审阅结论。自动规约必须使用绑定版本的执行回执。
    """
    user = get_current_user()
    if user is None:
        return _format_spec_mutation_error("未认证：缺少调用身份", 401)

    async with get_db_session() as db:
        try:
            request = ManualSpecVerificationRequest.model_validate({
                "expected_work_item_revision": expected_work_item_revision,
                "expected_rule_set_hash": expected_rule_set_hash,
                "operation_id": operation_id,
                "passed": passed,
            })
            result = await confirm_manual_spec(
                db,
                WorkItemPrincipal.from_request(user),
                uuid.UUID(work_item_id),
                uuid.UUID(rule_id),
                request,
                entrypoint="mcp",
            )
            await db.commit()
            return _format_spec_set_result(result)
        except (ValidationError, ValueError) as exc:
            await db.rollback()
            return _format_spec_mutation_error(str(exc), 422)
        except SpecMutationConflict as exc:
            await db.rollback()
            return _format_spec_mutation_error(str(exc), 409)
        except WorkItemStatusConflict:
            await db.rollback()
            return _format_spec_mutation_error("事项或规约版本已更新，请刷新后重试", 409)
        except HTTPException as exc:
            await db.rollback()
            return _format_spec_mutation_error(str(exc.detail), exc.status_code)


@mcp.tool()
async def emit_delivery_evidence(
    work_item_id: str,
    diff_content: str,
    commit_hash: str,
    operation_id: str,
    test_summary: str = "",
    base_revision: str | None = None,
) -> str:
    """回传编码变更证据：保存为不可篡改交付物并挂载待审阅标记，供人类在
    审阅台（Review Deck）中决策。跨项目越权会被拒绝。

    Args:
        work_item_id: 工作项 UUID
        diff_content: 完整 git diff 文本
        commit_hash: 变更所在提交 SHA
        operation_id: 本次证据上报的稳定键；重试必须复用。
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

        if item.project_id is None:
            from mcp_server.tools._helpers import format_error

            return format_error("交付证据必须关联项目", "work_item_id", work_item_id)

        principal = WorkItemPrincipal.from_request(user)
        spec_set = await read_executable_specs(db, principal, item.id)
        input_version = hashlib.sha256(json.dumps({
            "work_item_id": str(item.id),
            "work_item_revision": spec_set.work_item_revision,
            "rule_set_hash": spec_set.rule_set_hash,
        }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        try:
            artifact = await store_artifact(
                db,
                principal,
                project_id=item.project_id,
                work_item_id=item.id,
                repository_id=item.target_repository_id,
                input_version=input_version,
                content=diff_content.encode("utf-8"),
                kind="change_snapshot",
                trust_source="self_reported",
                operation_id=operation_id,
                base_revision=base_revision,
                head_revision=commit_hash,
                manifest={
                    "work_item_id": str(item.id),
                    "work_item_revision": spec_set.work_item_revision,
                    "rule_set_hash": spec_set.rule_set_hash,
                    "test_summary": test_summary,
                    "review_state": "pending_review",
                    "source": "mcp",
                },
            )
        except HTTPException as exc:
            await db.rollback()
            return _format_spec_mutation_error(str(exc.detail), exc.status_code)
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
                    "operation_id": artifact.operation_id,
                    "trust_source": artifact.trust_source,
                    "input_version": artifact.input_version,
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
_register_policy("replace_executable_task_specs", _ToolPolicy(
    resource="work_items", action="edit", project_source="object",
    model=WorkItem, object_id_argument="work_item_id"))
_register_policy("confirm_manual_executable_spec", _ToolPolicy(
    resource="work_items", action="edit", project_source="object",
    model=WorkItem, object_id_argument="work_item_id"))
