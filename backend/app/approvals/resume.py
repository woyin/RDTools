"""ADR-0002 suspended-step resume.

When an approval that gates an agent tool (`open_pr`) is decided `approved`,
`decide_approval` schedules `resume_agent_run` as a background task. This
re-executes ONLY the paused tool step against the persisted
`AgentRun.workspace_path`, appends a new `AgentRunStep`, and sets the run to
`completed` (or `failed` with a structured `error_code` per ADR-0002
decision 5). The LLM/runtime is NOT re-invoked.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime

from app.ai.agents.errors import classify_exception
from app.ai.agents.tools import call_tool, get_tool
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.agent_run import AgentRunStep
from app.models.approval import ApprovalRequest
from app.audit_logs.service import AuditService
from app.models.user import User

logger = logging.getLogger("app.approvals.resume")


def _parse_open_pr_args(description: str | None) -> dict:
    """Recover the paused open_pr arguments from the approval description.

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


async def resume_agent_run(
    *,
    run_id: uuid.UUID,
    approval_id: uuid.UUID,
    user_id: uuid.UUID,
) -> AgentRun | None:
    """Re-run the paused open_pr step for an approved agent run."""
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
            # Already resumed or terminal; do not double-fire.
            logger.info(
                "resume: run %s is status=%s, not awaiting_approval; skipping",
                run_id, run.status,
            )
            return run

        tool = get_tool("open_pr")
        if tool is None:
            logger.error("resume: open_pr tool not registered")
            return run

        # ADR-0002 decision 2: prefer the structured payload (set alongside
        # payload_json in _drive_existing_run) over parsing the description
        # text. The text parser is kept only as a fallback for approvals
        # created before the payload column existed.
        payload = approval.payload if hasattr(approval, "payload") else None
        if isinstance(payload, dict) and isinstance(payload.get("arguments"), dict):
            arguments = payload["arguments"]
        else:
            arguments = _parse_open_pr_args(approval.description)
        if not isinstance(arguments, dict) or "project_id" not in arguments:
            # Cannot resume without the project_id; mark failed.
            run.status = AgentRunStatus.failed.value
            run.error_code = "unknown"
            run.answer = "恢复执行失败：审批记录缺少 open_pr 参数。"
            run.finished_at = datetime.now(UTC)
            await event_service.broadcast(channel, {"type": "error", "message": run.answer})
            await session.commit()
            return run

        # Inject the persisted workspace so resume bypasses the in-memory cache.
        # `_resolve_project_workspace` checks the per-service cache first; we
        # pre-seed it by attaching the attribute to a fresh AIService below.
        from app.ai.service import AIService, _get_provider
        provider = _get_provider()
        user = await session.get(User, user_id)
        if user is None:
            run.status = AgentRunStatus.failed.value
            run.error_code = "unknown"
            run.answer = "恢复执行失败：发起人不存在。"
            run.finished_at = datetime.now(UTC)
            await session.commit()
            return run
        service = AIService(provider=provider, db=session, current_user=user)

        # Pre-seed the workspace cache so open_pr uses the persisted clone.
        if run.workspace_path:
            from app.ai.agents.code_tools import _WORKSPACE_ATTR
            from pathlib import Path
            cache = getattr(service, _WORKSPACE_ATTR, None)
            if cache is None:
                cache = {}
                setattr(service, _WORKSPACE_ATTR, cache)
            cache[("ws", arguments["project_id"])] = Path(run.workspace_path)

        # ADR-0002: tell SSE subscribers the run is being resumed so the
        # UI can show an in-progress state instead of jumping straight
        # from awaiting_approval to completed.
        run.status = AgentRunStatus.running.value
        await event_service.broadcast(channel, {
            "type": "resumed",
            "approval_id": str(approval_id),
            "tool": "open_pr",
        })

        try:
            observation = await call_tool(tool, service, arguments)
            next_index = (run.step_count or 0)
            session.add(
                AgentRunStep(
                    run_id=run.id,
                    index=next_index,
                    thought=f"审批通过，恢复执行 open_pr（来自 approval {approval_id}）",
                    tool="open_pr",
                    arguments_json=json.dumps(arguments, ensure_ascii=False),
                    observation=observation,
                )
            )
            run.step_count = next_index + 1
            run.status = AgentRunStatus.completed.value
            run.answer = observation
            await event_service.broadcast(channel, {
                "type": "step",
                "final": True,
                "step": {"tool": "open_pr", "observation": observation},
            })
        except Exception as exc:  # noqa: BLE001
            # ADR-0002 decision 5: run failed, approval stays approved.
            classified = classify_exception(exc)
            logger.exception(
                "resume: open_pr failed for run %s (code=%s)", run_id, classified.code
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

        # ADR-0002: audit the resume outcome for traceability parity with
        # the normal _drive_existing_run finish path.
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
            },
        )
        await session.commit()
        return run
