"""ADR-0002 suspended-step resume.

When an approval that gates an agent tool is decided `approved`,
`decide_approval` schedules `resume_agent_run` as a background task. This
re-executes ONLY the approved tool step against the persisted run state,
appends a new `AgentRunStep`, and sets the run to `completed` (or `failed`
with a structured `error_code` per ADR-0002 decision 5). The LLM/runtime is
NOT re-invoked, and the original approval decision is never modified.

Only explicitly registered resumable tools may be resumed; a structured
tool result that reports `error` fails the run instead of completing it.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.errors import classify_exception
from app.ai.agents.tools import call_tool, get_tool
from app.ai.service import AIService
from app.audit_logs.service import AuditService
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.agent_run import AgentRunStep
from app.models.approval import ApprovalRequest
from app.models.user import User

logger = logging.getLogger("app.approvals.resume")

#: Tools whose paused step may be re-executed on approval. Anything else is
#: recorded as a failure instead of being blindly re-run (the old behavior
#: re-ran open_pr no matter which tool had been approved).
RESUMABLE_TOOLS = frozenset(
    {
        "open_pr",
        "create_work_item",
        "assign_work_item",
        "update_work_item_status",
        "create_test_case",
    }
)


def _parse_open_pr_args(description: str | None) -> dict:
    """Recover legacy open_pr arguments from the approval description.

    Kept for存量 approvals whose payload predates the structured record.
    The description is written by `_drive_existing_run` in the format:
        工具: open_pr
        参数: {...json...}
        推理: ...
    """
    if not description:
        return {}
    for line in description.splitlines():
        line = line.strip()
        if line.startswith("参数:"):
            payload = line[len("参数:"):].strip()
            try:
                return json.loads(payload)
            except json.JSONDecodeError:
                logger.warning("resume: could not parse open_pr args: %r", payload)
                return {}
    return {}


def _extract_resume_action(
    approval: ApprovalRequest,
) -> tuple[str | None, dict | None]:
    """Return ``(tool_name, arguments)`` from the persisted record, or None.

    The structured payload ({"tool", "arguments"}) is authoritative; legacy
    approvals fall back to parsing the open_pr description text.
    """
    payload = getattr(approval, "payload", None)
    tool_name: str | None = None
    arguments: dict | None = None
    if isinstance(payload, dict):
        candidate = payload.get("tool")
        if isinstance(candidate, str):
            tool_name = candidate
        if isinstance(payload.get("arguments"), dict):
            arguments = payload["arguments"]
    if arguments is None:
        legacy = _parse_open_pr_args(approval.description)
        if legacy:
            tool_name = tool_name or "open_pr"
            arguments = legacy
    if tool_name is None or not isinstance(arguments, dict):
        return None, None
    return tool_name, arguments


def _missing_required_arguments(tool, arguments: dict) -> list[str]:
    """Validate the tool's registered required parameters against the args."""
    schema = getattr(tool, "parameters", None)
    if not isinstance(schema, dict):
        return []
    required = schema.get("required", [])
    return [name for name in required if name not in arguments]


def _classify_result(tool_name: str, observation: str) -> tuple[str, str, bool]:
    """Classify a tool observation into (persisted_text, error_code, failed).

    Tools report domain failures as structured ``{"error": ...}`` results;
    such a result must fail the run, never complete it. A successful open_pr
    result is explicitly marked ``local_only`` — the slice commits to a
    sandbox branch and has not created a provider PR.
    """
    try:
        result = json.loads(observation) if isinstance(observation, str) else observation
    except (json.JSONDecodeError, TypeError):
        return observation, "", False
    if not isinstance(result, dict):
        return observation, "", False
    if "error" in result:
        return observation, "tool_error", True
    if tool_name == "open_pr":
        result["local_only"] = True
        return json.dumps(result, ensure_ascii=False), "", False
    return observation, "", False


async def _mark_failed(
    session: AsyncSession,
    run: AgentRun,
    channel: str,
    *,
    error_code: str,
    answer: str,
) -> None:
    """Mark the run failed with a structured error code (ADR-0002)."""
    from app.events.service import event_service

    run.status = AgentRunStatus.failed.value
    run.error_code = error_code
    run.answer = answer
    run.finished_at = datetime.now(UTC)
    await event_service.broadcast(channel, {"type": "error", "message": answer})
    await session.commit()


async def _seed_workspace_cache(
    service: AIService, workspace_path: str, project_id: str
) -> None:
    """Pre-seed the workspace cache so open_pr uses the persisted clone."""
    from pathlib import Path

    from app.ai.agents.code_tools import _WORKSPACE_ATTR

    cache = getattr(service, _WORKSPACE_ATTR, None)
    if cache is None:
        cache = {}
        setattr(service, _WORKSPACE_ATTR, cache)
    cache[("ws", project_id)] = Path(workspace_path)


async def _execute_resumed_tool(
    session: AsyncSession,
    run: AgentRun,
    channel: str,
    tool_name: str,
    tool,
    service: AIService,
    arguments: dict,
    approval_id: uuid.UUID,
) -> None:
    """Re-run the approved tool and persist the resulting step.

    On a success-classified result the run is completed; on an exception or
    a structured error result it is marked failed with a structured error
    code (ADR-0002 decision 5: approval stays approved).
    """
    from app.events.service import event_service

    try:
        raw_observation = await call_tool(tool, service, arguments)
        observation, error_code, failed = _classify_result(tool_name, raw_observation)
        next_index = (run.step_count or 0)
        session.add(
            AgentRunStep(
                run_id=run.id,
                index=next_index,
                thought=(
                    f"审批通过，恢复执行 {tool_name}（来自 approval {approval_id}）"
                ),
                tool=tool_name,
                arguments_json=json.dumps(arguments, ensure_ascii=False),
                observation=observation,
            )
        )
        run.step_count = next_index + 1
        if failed:
            run.status = AgentRunStatus.failed.value
            run.error_code = error_code
            run.answer = f"工具 {tool_name} 返回失败结果：{observation}"
        else:
            run.status = AgentRunStatus.completed.value
            run.answer = observation
        await event_service.broadcast(channel, {
            "type": "step",
            "final": True,
            "step": {"tool": tool_name, "observation": observation},
            "status": run.status,
        })
        if failed:
            await event_service.broadcast(channel, {
                "type": "error",
                "message": run.answer,
                "error_code": error_code,
            })
    except Exception as exc:  # noqa: BLE001
        classified = classify_exception(exc)
        logger.exception(
            "resume: %s failed for run %s (code=%s)", tool_name, run.id, classified.code
        )
        run.status = AgentRunStatus.failed.value
        run.error_code = classified.code
        run.answer = classified.user_message
        await event_service.broadcast(channel, {
            "type": "error",
            "message": classified.user_message,
            "error_code": classified.code,
        })
    finally:
        run.finished_at = datetime.now(UTC)
        await event_service.broadcast(channel, {"type": "done", "status": run.status})


async def resume_agent_run(
    *,
    run_id: uuid.UUID,
    approval_id: uuid.UUID,
    user_id: uuid.UUID,
) -> AgentRun | None:
    """Re-run the paused approved step for an approved agent run."""
    from app.core.database import async_session
    async with async_session() as session:
        run = await session.get(AgentRun, run_id)
        if run is None:
            logger.warning("resume: agent run %s not found", run_id)
            return None
        approval = await session.get(ApprovalRequest, approval_id)
        if approval is None:
            logger.warning("resume: approval %s not found", approval_id)
            return None

        from app.events.service import event_service
        channel = str(run.id)

        if run.status != AgentRunStatus.awaiting_approval.value:
            logger.info(
                "resume: run %s is status=%s, not awaiting_approval; skipping",
                run_id, run.status,
            )
            # Idempotency: a second resume attempt must not repeat the
            # business action already executed by the first one.
            return run

        tool_name, arguments = _extract_resume_action(approval)
        if tool_name is None or arguments is None:
            await _mark_failed(
                session, run, channel,
                error_code="missing_arguments",
                answer="恢复执行失败：审批记录缺少可恢复的工具参数。",
            )
            return run

        tool = get_tool(tool_name)
        if tool is None or tool_name not in RESUMABLE_TOOLS:
            await _mark_failed(
                session, run, channel,
                error_code="unknown_tool",
                answer=f"恢复执行失败：工具 {tool_name} 未登记为可恢复动作。",
            )
            return run

        missing = _missing_required_arguments(tool, arguments)
        if missing:
            await _mark_failed(
                session, run, channel,
                error_code="missing_arguments",
                answer=f"恢复执行失败：{tool_name} 缺少参数 {missing}。",
            )
            return run

        # Inject the persisted workspace so resume bypasses the in-memory cache.
        from app.ai.service import AIService, _get_provider
        provider = _get_provider()
        user = await session.get(User, user_id)
        if user is None:
            await _mark_failed(
                session, run, channel,
                error_code="unknown",
                answer="恢复执行失败：发起人不存在。",
            )
            return run
        service = AIService(provider=provider, db=session, current_user=user)

        if run.workspace_path:
            await _seed_workspace_cache(service, run.workspace_path, str(arguments.get("project_id", "")))

        run.status = AgentRunStatus.running.value
        await event_service.broadcast(channel, {
            "type": "resumed",
            "approval_id": str(approval_id),
            "tool": tool_name,
        })

        await _execute_resumed_tool(
            session, run, channel, tool_name, tool, service, arguments, approval_id
        )

        await AuditService.log_action(
            session,
            user_id=user_id,
            action="agent.run.resume",
            entity_type="agent_run",
            entity_id=str(run.id),
            changes={
                "status": run.status,
                "error_code": run.error_code,
                "approval_id": str(approval_id),
                "tool": tool_name,
            },
        )
        await session.commit()
        return run
