"""AI decision ledger — append-only record of human decisions on AI outputs.

Retro/prompt-optimization data source: adoption rate and decision latency
per AI output type. Write paths share the caller's transaction so the
ledger can never diverge from the business change it certifies.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from statistics import mean, median
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_decision import AIDecisionEvent, AIDecisionType
from app.models.ai_draft import AIDraft, AIDraftStatus
from app.models.ai_schedule import AIScheduleSuggestion
from app.models.test_case_draft import TestCaseDraft


async def record_decision(
    db: AsyncSession,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    decision: str,
    user_id: uuid.UUID | None = None,
    note: str | None = None,
    project_id: uuid.UUID | None = None,
    generation_batch_id: uuid.UUID | None = None,
    task_type: str | None = None,
    prompt_version: str | None = None,
    generated_at: datetime | None = None,
) -> AIDecisionEvent:
    """Append one decision; flushes so the caller's commit makes it atomic."""
    if decision not in {item.value for item in AIDecisionType}:
        raise ValueError(f"未知的 AI 决策类型: {decision}")
    event = AIDecisionEvent(
        subject_type=subject_type,
        subject_id=subject_id,
        project_id=project_id,
        decision=decision,
        generation_batch_id=generation_batch_id,
        task_type=task_type,
        prompt_version=prompt_version,
        generated_at=generated_at,
        user_id=user_id,
        note=note,
    )
    db.add(event)
    await db.flush()
    return event


async def list_decisions(
    db: AsyncSession,
    *,
    subject_type: str | None = None,
    subject_id: uuid.UUID | None = None,
    limit: int = 100,
) -> list[AIDecisionEvent]:
    stmt = (
        select(AIDecisionEvent)
        .order_by(AIDecisionEvent.decided_at.desc())
        .limit(limit)
    )
    if subject_type is not None:
        stmt = stmt.where(AIDecisionEvent.subject_type == subject_type)
    if subject_id is not None:
        stmt = stmt.where(AIDecisionEvent.subject_id == subject_id)
    return list((await db.execute(stmt)).scalars().all())


async def decision_summary(
    db: AsyncSession,
    *,
    subject_type: str | None = None,
) -> dict:
    """Adoption metrics per decision value, e.g. {"accepted": 7, "rejected": 2}."""
    stmt = select(
        AIDecisionEvent.decision, func.count(AIDecisionEvent.id)
    ).group_by(AIDecisionEvent.decision)
    if subject_type is not None:
        stmt = stmt.where(AIDecisionEvent.subject_type == subject_type)
    return {decision: count for decision, count in (await db.execute(stmt)).all()}


def _new_bucket() -> dict[str, Any]:
    return {
        "accepted_count": 0,
        "modified_count": 0,
        "rejected_count": 0,
        "pending_count": 0,
        "unclassified_count": 0,
        "latency_seconds": [],
    }


def _add_cohort(
    bucket: dict[str, Any],
    state: str,
    generated_at: datetime | None,
    decided_at: datetime | None = None,
) -> None:
    if state in {"accepted", "modified", "rejected", "pending", "unclassified"}:
        key = f"{state}_count"
        bucket[key] += 1
    if generated_at is not None and decided_at is not None:
        seconds = (decided_at - generated_at).total_seconds()
        if seconds >= 0:
            bucket["latency_seconds"].append(seconds)


def _serialize_bucket(bucket: dict[str, Any]) -> dict[str, Any]:
    accepted = bucket["accepted_count"]
    modified = bucket["modified_count"]
    rejected = bucket["rejected_count"]
    pending = bucket["pending_count"]
    unclassified = bucket["unclassified_count"]
    decided = accepted + modified + rejected
    generated = decided + pending + unclassified
    known_generated = decided + pending
    latencies = bucket["latency_seconds"]
    return {
        "generated_count": generated,
        "decision_count": decided,
        "accepted_count": accepted,
        "modified_count": modified,
        "rejected_count": rejected,
        "pending_count": pending,
        "unclassified_count": unclassified,
        "adoption_denominator": decided,
        "adoption_rate": (
            (accepted + modified) / decided if decided else None
        ),
        "decision_rate_denominator": known_generated,
        "decision_rate": (
            decided / known_generated if known_generated else None
        ),
        "mean_decision_latency_seconds": (
            round(mean(latencies), 2) if latencies else None
        ),
        "p50_decision_latency_seconds": (
            round(median(latencies), 2) if latencies else None
        ),
        "latency_sample_count": len(latencies),
    }


def _event_cohort(event: AIDecisionEvent) -> dict[str, Any]:
    """Describe the cohort one deduplicated ledger event belongs to."""
    if (
        event.task_type is None
        or event.generation_batch_id is None
        or event.prompt_version is None
    ):
        return {
            "task_type": "unclassified",
            "prompt_version": "unclassified",
            "batch_id": "unclassified",
            "state": "unclassified",
            "generated_at": None,
        }
    return {
        "task_type": event.task_type,
        "prompt_version": event.prompt_version,
        "batch_id": str(event.generation_batch_id),
        "state": event.decision,
        "generated_at": event.generated_at,
        "decided_at": event.decided_at,
    }


async def _collect_ai_draft_cohorts(
    db: AsyncSession,
    project_id: uuid.UUID,
    pending_cohorts: list[tuple[str, uuid.UUID, str, str, datetime | None]],
    legacy_closed: set[tuple[str, uuid.UUID]],
) -> None:
    """An open AI draft is a pending sample; a closed one is a legacy gap."""
    ai_drafts = (await db.execute(select(
        AIDraft.id,
        AIDraft.status,
        AIDraft.kind,
        AIDraft.prompt_version,
        AIDraft.created_at,
    ).where(AIDraft.project_id == project_id))).all()
    for draft in ai_drafts:
        if draft.status == AIDraftStatus.pending.value:
            pending_cohorts.append((
                "ai_draft", draft.id, draft.kind, draft.prompt_version or "unknown",
                draft.created_at,
            ))
        elif draft.status in {AIDraftStatus.accepted.value, AIDraftStatus.rejected.value}:
            legacy_closed.add(("ai_draft", draft.id))


async def _collect_test_draft_cohorts(
    db: AsyncSession,
    project_id: uuid.UUID,
    pending_cohorts: list[tuple[str, uuid.UUID, str, str, datetime | None]],
    legacy_closed: set[tuple[str, uuid.UUID]],
) -> None:
    """An undecided test-case draft is a pending sample; a decided one is legacy."""
    test_drafts = (await db.execute(select(
        TestCaseDraft.id,
        TestCaseDraft.accepted,
        TestCaseDraft.prompt_version,
        TestCaseDraft.created_at,
    ).where(TestCaseDraft.project_id == project_id))).all()
    for draft in test_drafts:
        if draft.accepted is None:
            pending_cohorts.append((
                "test_case_draft", draft.id, "test_case_draft", draft.prompt_version or "unknown",
                draft.created_at,
            ))
        else:
            legacy_closed.add(("test_case_draft", draft.id))


async def _collect_schedule_cohorts(
    db: AsyncSession,
    project_id: uuid.UUID,
    pending_cohorts: list[tuple[str, uuid.UUID, str, str, datetime | None]],
    legacy_closed: set[tuple[str, uuid.UUID]],
) -> None:
    """An undecided schedule suggestion is a pending sample; a decided one is legacy."""
    schedule_drafts = (await db.execute(select(
        AIScheduleSuggestion.id,
        AIScheduleSuggestion.accepted,
        AIScheduleSuggestion.created_at,
    ).where(AIScheduleSuggestion.project_id == project_id))).all()
    for draft in schedule_drafts:
        if draft.accepted is None:
            pending_cohorts.append((
                "ai_schedule_suggestion", draft.id, "schedule", "unknown", draft.created_at,
            ))
        else:
            legacy_closed.add(("ai_schedule_suggestion", draft.id))


async def project_decision_metrics(
    db: AsyncSession,
    project_id: uuid.UUID,
) -> dict[str, Any]:
    """Aggregate scoped generation outcomes without guessing legacy ownership.

    A persisted draft is the current generation-batch unit. Decisions are
    deduplicated by subject, pending samples come from the owning draft tables,
    and old closed drafts without a project-linked ledger event are exposed
    only as unclassified counts.
    """
    rows = list((await db.scalars(
        select(AIDecisionEvent)
        .where(AIDecisionEvent.project_id == project_id)
        .order_by(AIDecisionEvent.decided_at, AIDecisionEvent.id)
    )).all())
    decisions_by_subject: dict[tuple[str, uuid.UUID], AIDecisionEvent] = {}
    for row in rows:
        decisions_by_subject.setdefault((row.subject_type, row.subject_id), row)

    overall = _new_bucket()
    by_task_type: dict[str, dict[str, Any]] = {}
    by_prompt_version: dict[str, dict[str, Any]] = {}
    by_generation_batch: dict[str, dict[str, Any]] = {}
    scoped_subjects = set(decisions_by_subject)

    def add(
        *,
        task_type: str,
        prompt_version: str,
        batch_id: str,
        state: str,
        generated_at: datetime | None,
        decided_at: datetime | None = None,
    ) -> None:
        _add_cohort(overall, state, generated_at, decided_at)
        for groups, key in (
            (by_task_type, task_type),
            (by_prompt_version, prompt_version),
            (by_generation_batch, batch_id),
        ):
            _add_cohort(groups.setdefault(key, _new_bucket()), state, generated_at, decided_at)

    for event in decisions_by_subject.values():
        add(**_event_cohort(event))

    legacy_closed: set[tuple[str, uuid.UUID]] = set()
    pending_cohorts: list[tuple[str, uuid.UUID, str, str, datetime | None]] = []

    await _collect_ai_draft_cohorts(db, project_id, pending_cohorts, legacy_closed)
    await _collect_test_draft_cohorts(db, project_id, pending_cohorts, legacy_closed)
    await _collect_schedule_cohorts(db, project_id, pending_cohorts, legacy_closed)

    for subject_type, subject_id, task_type, prompt_version, generated_at in pending_cohorts:
        if (subject_type, subject_id) not in scoped_subjects:
            add(
                task_type=task_type,
                prompt_version=prompt_version,
                batch_id=str(subject_id),
                state="pending",
                generated_at=generated_at,
            )
    for _subject in legacy_closed - scoped_subjects:
        add(
            task_type="unclassified",
            prompt_version="unclassified",
            batch_id="unclassified",
            state="unclassified",
            generated_at=None,
        )

    return {
        "project_id": str(project_id),
        **_serialize_bucket(overall),
        "by_task_type": {
            key: _serialize_bucket(value) for key, value in sorted(by_task_type.items())
        },
        "by_prompt_version": {
            key: _serialize_bucket(value)
            for key, value in sorted(by_prompt_version.items())
        },
        "by_generation_batch": {
            key: _serialize_bucket(value)
            for key, value in sorted(by_generation_batch.items())
        },
    }
