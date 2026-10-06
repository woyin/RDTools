"""Background project report drafts (JR-AI08).

The synchronous draft endpoint used to run data assembly plus the model call
inside one HTTP request; slow upstreams turned into 504s at the reverse
proxy. Report drafts are now durable system jobs: the API enqueues an
``ExecutionJob`` (action ``project_report_draft``) and returns the task id
immediately, and the existing execution worker generates the draft under a
total wall-clock budget (assembly + every model call + every retry).

Draft semantics are unchanged: a generated draft is still ``pending`` and
requires explicit human acceptance before publication.
"""

from __future__ import annotations

import time
import uuid
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.providers.base import (
    AIInvalidResponseError,
    AIUpstreamUnavailableError,
)
from app.ai.report_drafts import narrative_placeholder_values
from app.models.execution_job import ExecutionJob, ExecutionJobAction

REPORT_DRAFT_JOB_ACTION = ExecutionJobAction.project_report_draft.value
REPORT_DRAFT_KIND = "project_report_draft"
_REPORT_TYPES = {"daily", "weekly", "retrospective"}


class ReportDraftJobError(Exception):
    """A report draft task failed; ``code`` is a stable product error code."""

    def __init__(self, code: str, message: str, attempts: list[dict] | None = None):
        self.code = code
        self.message = message
        self.attempts = attempts or []
        super().__init__(message)


def validate_report_draft_payload(project_id: uuid.UUID, payload: dict) -> None:
    """Structural validation used by the recovery classifier (no DB access)."""
    if payload.get("kind") != REPORT_DRAFT_KIND:
        raise ValueError("report_draft_kind_invalid")
    if payload.get("project_id") != str(project_id):
        raise ValueError("report_draft_project_invalid")
    if payload.get("report_type") not in _REPORT_TYPES:
        raise ValueError("report_draft_type_invalid")
    try:
        uuid.UUID(str(payload.get("user_id")))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("report_draft_user_invalid") from exc
    if payload.get("report_type") == "retrospective":
        try:
            uuid.UUID(str(payload.get("sprint_id")))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("report_draft_sprint_invalid") from exc
    else:
        if not isinstance(payload.get("date_from"), str) or not isinstance(
            payload.get("date_to"), str
        ):
            raise ValueError("report_draft_period_invalid")


def report_draft_task_status(job: ExecutionJob) -> dict[str, Any]:
    """Projection of a job row for the draft task status endpoint."""
    payload = job.payload if isinstance(job.payload, dict) else {}
    status_map = {
        "pending": "queued",
        "leased": "generating",
        "running": "generating",
        "succeeded": "succeeded",
        "failed": "failed",
        "cancelled": "cancelled",
        "awaiting_approval": "generating",
    }
    return {
        "task_id": str(job.id),
        "status": status_map.get(job.status, job.status),
        "draft_id": payload.get("draft_id"),
        "error_code": job.error_code,
        "error_detail": job.error_detail,
        "attempt_count": payload.get("attempt_count"),
        "attempts": payload.get("attempts") or [],
    }


async def enqueue_project_report_draft(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    report_type: str,
    date_from: Any = None,
    date_to: Any = None,
    sprint_id: uuid.UUID | None = None,
) -> ExecutionJob:
    """Persist the task intent; the worker performs the actual generation."""
    payload: dict[str, Any] = {
        "kind": REPORT_DRAFT_KIND,
        "project_id": str(project_id),
        "user_id": str(user_id),
        "report_type": report_type,
    }
    if report_type == "retrospective":
        payload["sprint_id"] = str(sprint_id)
    else:
        payload["date_from"] = str(date_from)
        payload["date_to"] = str(date_to)
    validate_report_draft_payload(project_id, payload)
    job = ExecutionJob(
        project_id=project_id,
        action=REPORT_DRAFT_JOB_ACTION,
        idempotency_key=None,
        payload=payload,
        lineage_status="system",
    )
    db.add(job)
    await db.flush()
    return job


async def _assemble_report_inputs(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    user: Any,
    report_type: str,
    report_from: date,
    report_to: date,
    sprint_id: uuid.UUID | None,
) -> tuple[dict, list, list, str, date]:
    """Deterministic data assembly shared by the worker and automation paths."""
    from app.ai.report_drafts import visible_report_activity, visible_report_references
    from app.models.sprint import Sprint
    from app.reports.management import build_project_management_report

    if report_type == "retrospective":
        assert sprint_id is not None
        sprint = await db.get(Sprint, sprint_id)
        if sprint is None or sprint.project_id != project_id:
            raise ReportDraftJobError("sprint_missing", "项目迭代不存在")
        if sprint.start_date is None or sprint.end_date is None:
            raise ReportDraftJobError(
                "sprint_period_invalid", "迭代回顾需要迭代开始和结束日期"
            )
        report_from, report_to = sprint.start_date, sprint.end_date
        source_ref = str(sprint.id)
    else:
        source_ref = f"{report_type}:{report_from}:{report_to}"

    as_of = date.today()
    report = await build_project_management_report(
        db,
        project_id=project_id,
        user=user,
        date_from=report_from,
        date_to=report_to,
        as_of=as_of,
    )
    metrics = report.model_dump(mode="json")
    references = await visible_report_references(db, user=user, project_id=project_id)
    activity_events = await visible_report_activity(
        db,
        project_id=project_id,
        date_from=report_from.isoformat(),
        date_to=report_to.isoformat(),
        references=references,
    )
    metrics["activity_events"] = activity_events
    if report_type == "retrospective":
        from app.sprint_reports.service import SprintReportService

        assert sprint_id is not None
        sprint_reports = SprintReportService(db)
        burndown = await sprint_reports.get_burndown(sprint_id)
        flow = await sprint_reports.get_cumulative_flow(sprint_id)
        metrics["sprint_history"] = {
            "burndown": burndown.model_dump(mode="json"),
            "cumulative_flow": flow.model_dump(mode="json"),
        }
    return metrics, references, activity_events, source_ref, as_of


async def _generate_narrative_or_raise(
    provider: Any,
    *,
    report_type: str,
    report_from: date,
    report_to: date,
    metrics: dict,
    references: list,
    activity_events: list,
    timeout_seconds: int,
    as_of: date | None = None,
    max_attempts: int = 1,
    render_values: dict | None = None,
    deadline: float | None = None,
) -> dict:
    """Bounded model calls; maps every failure to a stable product code.

    ``max_attempts`` is at most 2 (R8-R01): the first rejection in this session
    triggers one repair round-trip that carries the validation reason back to the
    model. Every attempt and its outcome are recorded on the draft payload so the
    task detail shows why a repair happened. All attempts share the caller's
    total task budget: ``deadline`` is a ``time.monotonic()`` instant and each
    attempt gets whatever is left of it, so the repair round-trip can never push
    the task past its 180-second limit.
    """
    from app.ai.report_drafts import generate_report_narrative

    attempts: list[dict] = []
    repair: str | None = None
    last_error: ReportDraftJobError | None = None
    narrative: dict = {}
    total_attempts = max(1, min(int(max_attempts), 2))
    for number in range(1, total_attempts + 1):
        attempt: dict = {"attempt": number, "reason": repair or "initial"}
        attempt_timeout = int(timeout_seconds)
        if deadline is not None:
            attempt_timeout = max(1, min(attempt_timeout, int(deadline - time.monotonic())))
        try:
            narrative = await generate_report_narrative(
                provider,
                report_type=report_type,
                date_from=report_from.isoformat(),
                date_to=report_to.isoformat(),
                metrics=metrics,
                references=references,
                activity_events=activity_events,
                timeout_seconds=attempt_timeout,
                as_of=as_of.isoformat() if as_of else None,
                repair=repair,
                render_values=render_values,
            )
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            code = detail.get("code") if isinstance(detail, dict) else None
            upstream_message = detail.get("detail") if isinstance(detail, dict) else None
            if code == "ai_invalid_project_report_narrative":
                # R8-W01: the operator sees the real validation reason, never a
                # misleading "HTTP 502" that reads like an upstream outage.
                reason = str(detail.get("message") or "生成内容包含未经核实的数字，已拒绝")
            else:
                reason = str(upstream_message) if upstream_message else ""
            attempts.append(
                {
                    **attempt,
                    "outcome": "rejected",
                    "code": code,
                    **({"detail": reason} if reason else {}),
                }
            )
            last_error = ReportDraftJobError(
                code or "ai_report_draft_failed",
                "AI 报告生成失败"
                + (f"（{reason}）" if reason else f"（HTTP {exc.status_code}）"),
            )
            if number >= total_attempts or code != "ai_invalid_project_report_narrative":
                break
            repair = reason
            continue
        except AIUpstreamUnavailableError:
            attempts.append({**attempt, "outcome": "upstream_unavailable"})
            last_error = ReportDraftJobError(
                "ai_report_draft_upstream_error",
                "AI 上游服务出错，报告生成失败，请稍后重试",
            )
            break
        except AIInvalidResponseError as exc:
            attempts.append({**attempt, "outcome": "invalid_response", "code": exc.code})
            last_error = ReportDraftJobError(
                "ai_report_draft_invalid_response",
                f"AI 返回的报告未通过校验（{exc.code}），已放弃本次草稿，请重试",
            )
            break
        except Exception:  # noqa: BLE001
            attempts.append({**attempt, "outcome": "upstream_error"})
            last_error = ReportDraftJobError(
                "ai_report_draft_upstream_error",
                "AI 上游服务出错，报告生成失败，请稍后重试",
            )
            break
        attempts.append({**attempt, "outcome": "succeeded"})
        narrative["attempts"] = attempts
        return narrative

    # Exhausted: keep the attempt history on the error so the task detail shows it.
    assert last_error is not None
    history = "; ".join(
        f"第{row['attempt']}次({row['outcome']}"
        + (f":{row['detail']}" if row.get("detail") else "")
        + ")"
        for row in attempts
    )
    last_error.attempts = attempts
    last_error.message = f"{last_error.message}［{history}］"
    raise last_error


async def _persist_report_draft(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    report_type: str,
    report_from: date,
    report_to: date,
    as_of: date,
    source_ref: str,
    metrics: dict,
    references: list,
    narrative: dict,
    provider: Any,
    model: Any,
):
    """Create the pending AIDraft; callers must commit."""
    from app.ai.router import _summary_source_hash
    from app.models.ai_draft import AIDraft, AIDraftKind, AIDraftStatus

    payload_out = {
        "report_type": report_type,
        "date_from": report_from.isoformat(),
        "date_to": report_to.isoformat(),
        "as_of": as_of.isoformat(),
        "metrics": metrics,
        "narrative": narrative,
        "references": references,
    }
    draft = AIDraft(
        project_id=project_id,
        kind=AIDraftKind.project_report.value,
        created_by=user_id,
        payload_schema_version=1,
        payload=payload_out,
        source_ref=source_ref,
        source_hash=_summary_source_hash(payload_out),
        generation_mode=type(provider).__name__,
        generation_model=model,
        prompt_version="project-report.v1",
        status=AIDraftStatus.pending.value,
        revision=1,
    )
    db.add(draft)
    await db.flush()
    return draft


async def create_sync_project_report_draft(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    user: Any,
    report_type: str,
    date_from: date,
    date_to: date,
    ai_service: Any,
    timeout_seconds: int,
):
    """Synchronous generation path for the automation runner.

    The automation already runs inside a worker job with its own usage
    context bound to ``ai_service.provider``, so no extra context is created
    here. Returns the pending AIDraft; raises :class:`ReportDraftJobError`
    on timeout or validation failure.
    """
    metrics, references, activity_events, source_ref, as_of = (
        await _assemble_report_inputs(
            db,
            project_id=project_id,
            user=user,
            report_type=report_type,
            report_from=date_from,
            report_to=date_to,
            sprint_id=None,
        )
    )
    provider = ai_service.provider
    model = getattr(provider, "model", None)
    # R8-R01: the automation path shares the placeholder renderer and the single
    # bounded repair round-trip with the background task path.
    render_values = narrative_placeholder_values(
        report_type=report_type,
        date_from=date_from.isoformat(),
        date_to=date_to.isoformat(),
        as_of=as_of.isoformat(),
        metrics=metrics,
        activity_events=activity_events,
    )
    narrative = await _generate_narrative_or_raise(
        provider,
        report_type=report_type,
        report_from=date_from,
        report_to=date_to,
        metrics=metrics,
        references=references,
        activity_events=activity_events,
        timeout_seconds=timeout_seconds,
        as_of=as_of,
        max_attempts=2,
        render_values=render_values,
    )
    return await _persist_report_draft(
        db,
        project_id=project_id,
        user_id=user.id,
        report_type=report_type,
        report_from=date_from,
        report_to=date_to,
        as_of=as_of,
        source_ref=source_ref,
        metrics=metrics,
        references=references,
        narrative=narrative,
        provider=provider,
        model=model,
    )


async def execute_project_report_draft(
    db: AsyncSession,
    job: ExecutionJob,
    *,
    total_budget_seconds: int,
    draft_timeout_seconds: int,
) -> uuid.UUID:
    """Generate the report draft for one claimed job; returns the draft id.

    ``total_budget_seconds`` bounds the whole task (assembly + model calls +
    retries). Raises :class:`ReportDraftJobError` with a stable code on
    timeout or failure; the worker records it on the job row.
    """
    from app.ai.providers.base import AIUsageContext, bind_usage_context
    from app.ai.service import AIService
    from app.models.user import User

    started = time.monotonic()
    payload = job.payload if isinstance(job.payload, dict) else {}
    validate_report_draft_payload(job.project_id, payload)
    report_type = payload["report_type"]
    user_id = uuid.UUID(str(payload["user_id"]))

    project_id = job.project_id
    sprint_id: uuid.UUID | None = None
    if report_type == "retrospective":
        sprint_id = uuid.UUID(str(payload["sprint_id"]))
        report_from = report_to = date.today()  # refined by sprint lookup
    else:
        report_from = date.fromisoformat(str(payload["date_from"]))
        report_to = date.fromisoformat(str(payload["date_to"]))

    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise ReportDraftJobError("initiator_missing", "发起人不存在或已被禁用")
    metrics, references, activity_events, source_ref, as_of = (
        await _assemble_report_inputs(
            db,
            project_id=project_id,
            user=user,
            report_type=report_type,
            report_from=report_from,
            report_to=report_to,
            sprint_id=sprint_id,
        )
    )
    render_values = narrative_placeholder_values(
        report_type=report_type,
        date_from=report_from.isoformat(),
        date_to=report_to.isoformat(),
        as_of=as_of.isoformat(),
        metrics=metrics,
        activity_events=activity_events,
    )

    ai_service = AIService()
    model = getattr(ai_service.provider, "model", None)
    usage_context = AIUsageContext(
        project_id=project_id,
        user_id=user_id,
        task_type=f"project_report_{report_type}",
        feature_id="report.draft",
        model_name=model,
        subject_id=source_ref,
        job_id=job.id,
        prompt_version="project-report.v1",
    )
    provider = bind_usage_context(ai_service.provider, usage_context)
    remaining = total_budget_seconds - (time.monotonic() - started)
    if remaining <= 0:
        raise ReportDraftJobError(
            "ai_report_draft_timeout",
            "报告生成超出总时限，已终止（数据组装阶段超时）",
        )
    narrative_timeout = max(1, min(int(draft_timeout_seconds), int(remaining)))
    narrative = await _generate_narrative_or_raise(
        provider,
        report_type=report_type,
        report_from=report_from,
        report_to=report_to,
        metrics=metrics,
        references=references,
        activity_events=activity_events,
        timeout_seconds=narrative_timeout,
        as_of=as_of,
        max_attempts=2,
        render_values=render_values,
        deadline=started + float(total_budget_seconds),
    )

    draft = await _persist_report_draft(
        db,
        project_id=project_id,
        user_id=user_id,
        report_type=report_type,
        report_from=report_from,
        report_to=report_to,
        as_of=as_of,
        source_ref=source_ref,
        metrics=metrics,
        references=references,
        narrative=narrative,
        provider=provider,
        model=model,
    )
    job.payload = {
        **payload,
        "draft_id": str(draft.id),
        "attempts": narrative.get("attempts") or [],
        "attempt_count": len(narrative.get("attempts") or []),
    }
    return draft.id
