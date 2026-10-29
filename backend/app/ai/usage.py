"""Persist attributable provider usage independently from business transactions."""

from __future__ import annotations

import inspect
import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.pricing import calculate_cost_usd
from app.ai.providers.base import (
    AIUsageContext,
    AIUsageObservation,
    current_usage_context,
)
from app.core.database import async_session
from app.core.observability.logging import get_logger
from app.models.ai_usage import AIUsageRecord

logger = get_logger("app.ai.usage")


def _attribution_values(
    *,
    project_id: uuid.UUID | None,
    task_type: str,
    provider: str,
    model: str,
    user_id: uuid.UUID | None,
    subject_id: str | None,
    run_id: uuid.UUID | None,
    job_id: uuid.UUID | None,
    attempt_id: uuid.UUID | None,
    work_item_id: uuid.UUID | None,
    draft_id: uuid.UUID | None,
    prompt_version: str | None,
    feature_id: str | None,
    budget_reservation_id: uuid.UUID | None,
) -> tuple[Any, ...]:
    return (
        project_id,
        task_type,
        provider,
        model,
        user_id,
        subject_id,
        run_id,
        job_id,
        attempt_id,
        work_item_id,
        draft_id,
        prompt_version,
        feature_id,
        budget_reservation_id,
    )


def _existing_attribution(record: AIUsageRecord) -> tuple[Any, ...]:
    return _attribution_values(
        project_id=record.project_id,
        task_type=record.task_type,
        provider=record.provider,
        model=record.model,
        user_id=record.user_id,
        subject_id=record.subject_id,
        run_id=record.run_id,
        job_id=record.job_id,
        attempt_id=record.attempt_id,
        work_item_id=record.work_item_id,
        draft_id=record.draft_id,
        prompt_version=record.prompt_version,
        feature_id=record.feature_id,
        budget_reservation_id=record.budget_reservation_id,
    )


def _validate_usage_lineage(
    *,
    project_id: uuid.UUID | None,
    job_id: uuid.UUID | None,
    attempt_id: uuid.UUID | None,
    work_item_id: uuid.UUID | None,
) -> None:
    """Execution lineage must resolve to one project and one job."""
    if project_id is None and any((job_id, attempt_id, work_item_id)):
        raise ValueError("usage_project_required_for_execution_lineage")
    if attempt_id is not None and job_id is None:
        raise ValueError("usage_attempt_requires_job")


def _validate_usage_measurements(
    prompt_tokens: int | None,
    completion_tokens: int | None,
    cached_tokens: int | None,
    total_tokens: int | None,
    latency_ms: int | None,
) -> None:
    """Token and latency counts are never negative."""
    for value in (prompt_tokens, completion_tokens, cached_tokens, total_tokens, latency_ms):
        if value is not None and value < 0:
            raise ValueError("usage_measurement_invalid")


def _validate_usage_request(
    *,
    call_id: str,
    project_id: uuid.UUID | None,
    job_id: uuid.UUID | None,
    attempt_id: uuid.UUID | None,
    work_item_id: uuid.UUID | None,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    cached_tokens: int | None,
    total_tokens: int | None,
    latency_ms: int | None,
    outcome_status: str,
) -> None:
    """Reject an observation that cannot be attributed or measured."""
    if not call_id or len(call_id) > 255:
        raise ValueError("usage_call_id_invalid")
    _validate_usage_lineage(
        project_id=project_id,
        job_id=job_id,
        attempt_id=attempt_id,
        work_item_id=work_item_id,
    )
    _validate_usage_measurements(
        prompt_tokens, completion_tokens, cached_tokens, total_tokens, latency_ms
    )
    if outcome_status not in {"success", "error", "incomplete"}:
        raise ValueError("usage_outcome_status_invalid")


def _bounded_provider_fields(
    provider_request_id: str | None,
    provider_details: str | None,
) -> tuple[str | None, str | None]:
    """Provider-supplied text is truncated to the storage width, never rejected."""
    if provider_request_id is not None and len(provider_request_id) > 255:
        provider_request_id = provider_request_id[:255]
    if provider_details is not None and len(provider_details) > 16_000:
        provider_details = provider_details[:16_000]
    return provider_request_id, provider_details


def _effective_total_tokens(
    prompt_tokens: int | None,
    completion_tokens: int | None,
    total_tokens: int | None,
) -> int | None:
    """Keep the provider's own total; sum the two halves only when it is absent."""
    if total_tokens is None and prompt_tokens is not None and completion_tokens is not None:
        return prompt_tokens + completion_tokens
    return total_tokens


def _usage_cost(
    *,
    model: str,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    cached_tokens: int | None,
    pricing_version: str,
) -> Decimal | None:
    """Price only fully measured calls; a partial observation stays unpriced."""
    if prompt_tokens is None or completion_tokens is None:
        return None
    return calculate_cost_usd(
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cached_tokens=cached_tokens,
        pricing_version=pricing_version,
    )


def _measurement_status(
    cost: Decimal | None,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    total_tokens: int | None,
    cached_tokens: int | None,
) -> str:
    """Name what the provider reported: priced, tokens only, or unknown."""
    has_measurement = any(
        value is not None
        for value in (prompt_tokens, completion_tokens, total_tokens, cached_tokens)
    )
    return "measured" if cost is not None else ("tokens_only" if has_measurement else "unknown")


async def _find_matching_usage(
    db: AsyncSession,
    call_id: str,
    *,
    attribution: tuple[Any, ...],
    prompt_tokens: int | None,
    completion_tokens: int | None,
    cached_tokens: int | None,
    total_tokens: int | None,
    outcome_status: str,
) -> AIUsageRecord | None:
    """Load the row for one call ID and reject a different observation."""
    existing = await db.scalar(
        select(AIUsageRecord).where(AIUsageRecord.call_id == call_id)
    )
    if existing is None:
        return None
    _ensure_same_observation(
        existing,
        attribution=attribution,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cached_tokens=cached_tokens,
        total_tokens=total_tokens,
        outcome_status=outcome_status,
    )
    return existing


async def record_ai_usage(
    db: AsyncSession,
    *,
    call_id: str,
    project_id: uuid.UUID | None,
    task_type: str,
    provider: str,
    model: str,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    cached_tokens: int | None = 0,
    total_tokens: int | None = None,
    latency_ms: int | None = None,
    user_id: uuid.UUID | None = None,
    subject_id: str | None = None,
    run_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
    attempt_id: uuid.UUID | None = None,
    work_item_id: uuid.UUID | None = None,
    draft_id: uuid.UUID | None = None,
    prompt_version: str | None = None,
    feature_id: str | None = None,
    budget_reservation_id: uuid.UUID | None = None,
    pricing_version: str = "2026-q1",
    outcome_status: str = "success",
    provider_request_id: str | None = None,
    provider_details: str | None = None,
) -> tuple[bool, AIUsageRecord]:
    """Persist one provider observation; reject a call ID reused for other inputs."""
    _validate_usage_request(
        call_id=call_id,
        project_id=project_id,
        job_id=job_id,
        attempt_id=attempt_id,
        work_item_id=work_item_id,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cached_tokens=cached_tokens,
        total_tokens=total_tokens,
        latency_ms=latency_ms,
        outcome_status=outcome_status,
    )
    provider_request_id, provider_details = _bounded_provider_fields(
        provider_request_id, provider_details
    )
    total_tokens = _effective_total_tokens(prompt_tokens, completion_tokens, total_tokens)

    attribution = _attribution_values(
        project_id=project_id,
        task_type=task_type,
        provider=provider,
        model=model,
        user_id=user_id,
        subject_id=subject_id,
        run_id=run_id,
        job_id=job_id,
        attempt_id=attempt_id,
        work_item_id=work_item_id,
        draft_id=draft_id,
        prompt_version=prompt_version,
        feature_id=feature_id,
        budget_reservation_id=budget_reservation_id,
    )
    existing = await _find_matching_usage(
        db,
        call_id,
        attribution=attribution,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cached_tokens=cached_tokens,
        total_tokens=total_tokens,
        outcome_status=outcome_status,
    )
    if existing is not None:
        return True, existing

    cost = _usage_cost(
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cached_tokens=cached_tokens,
        pricing_version=pricing_version,
    )
    measurement_status = _measurement_status(
        cost, prompt_tokens, completion_tokens, total_tokens, cached_tokens
    )
    record = AIUsageRecord(
        call_id=call_id,
        project_id=project_id,
        user_id=user_id,
        task_type=task_type,
        subject_id=subject_id,
        run_id=run_id,
        job_id=job_id,
        attempt_id=attempt_id,
        work_item_id=work_item_id,
        draft_id=draft_id,
        provider=provider,
        model=model,
        prompt_version=prompt_version,
        feature_id=feature_id,
        budget_reservation_id=budget_reservation_id,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cached_tokens=cached_tokens,
        total_tokens=total_tokens,
        latency_ms=latency_ms,
        pricing_version=pricing_version,
        cost_usd=cost,
        measurement_status=measurement_status,
        allocation_status="allocated" if project_id is not None else "unallocated",
        outcome_status=outcome_status,
        provider_request_id=provider_request_id,
        provider_details=provider_details,
    )
    try:
        async with db.begin_nested():
            db.add(record)
            await db.flush()
    except IntegrityError:
        existing = await _find_matching_usage(
            db,
            call_id,
            attribution=attribution,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cached_tokens=cached_tokens,
            total_tokens=total_tokens,
            outcome_status=outcome_status,
        )
        if existing is None:
            raise
        return True, existing
    await db.refresh(record)
    return False, record


def _ensure_same_observation(
    record: AIUsageRecord,
    *,
    attribution: tuple[Any, ...],
    prompt_tokens: int | None,
    completion_tokens: int | None,
    cached_tokens: int | None,
    total_tokens: int | None,
    outcome_status: str,
) -> None:
    if _existing_attribution(record) != attribution:
        raise ValueError("usage_call_id_attribution_conflict")
    if (
        record.prompt_tokens != prompt_tokens
        or record.completion_tokens != completion_tokens
        or record.cached_tokens != cached_tokens
        or record.total_tokens != total_tokens
        or record.outcome_status != outcome_status
    ):
        raise ValueError("usage_call_id_observation_conflict")


async def persist_provider_observation(observation: AIUsageObservation) -> None:
    """Commit provider metadata in its own transaction, independent of caller work."""
    context = current_usage_context() or AIUsageContext()
    details = json.dumps(dict(observation.provider_details), ensure_ascii=False)
    try:
        async with async_session() as session:
            _, record = await record_ai_usage(
                session,
                call_id=observation.call_id,
                project_id=context.project_id,
                task_type=context.task_type,
                provider=observation.provider,
                model=observation.model,
                prompt_tokens=observation.prompt_tokens,
                completion_tokens=observation.completion_tokens,
                total_tokens=observation.total_tokens,
                cached_tokens=observation.cached_tokens,
                latency_ms=observation.latency_ms,
                user_id=context.user_id,
                subject_id=context.subject_id,
                run_id=context.run_id,
                job_id=context.job_id,
                attempt_id=context.attempt_id,
                work_item_id=context.work_item_id,
                draft_id=context.draft_id,
                prompt_version=context.prompt_version,
                feature_id=context.feature_id,
                budget_reservation_id=context.budget_reservation_id,
                outcome_status=observation.status,
                provider_request_id=observation.request_id,
                provider_details=details,
            )
            from app.ai.budget import settle_ai_budget

            await settle_ai_budget(
                session, context.budget_reservation_id, observation, record,
            )
            await session.commit()
    except Exception as exc:
        logger.error("AI usage persistence failed (%s)", type(exc).__name__)


def install_usage_observer(provider: Any) -> None:
    """Attach durable accounting once while preserving a caller observer."""
    if not hasattr(provider, "usage_observer") or getattr(
        provider, "_rdtools_usage_observer_installed", False
    ):
        return
    previous = provider.usage_observer

    async def observer(observation: AIUsageObservation) -> None:
        await persist_provider_observation(observation)
        if previous is not None:
            result = previous(observation)
            if inspect.isawaitable(result):
                await result

    provider.usage_observer = observer
    provider._rdtools_usage_observer_installed = True
