"""Tests for T10: attributable AI usage and cost records."""

import uuid
from decimal import Decimal
import pytest
from sqlalchemy import select

from app.ai.pricing import calculate_cost_usd
from app.ai.usage import record_ai_usage
from app.models.ai_usage import AIUsageRecord


@pytest.mark.ai_native_usage
def test_pricing_calculator_calculates_exact_cost():
    """T10: Calculate cost with exact Decimal precision."""
    # 10,000 prompt tokens + 1,000 completion tokens on claude-3-5-sonnet ($3/M in, $15/M out)
    cost = calculate_cost_usd("claude-3-5-sonnet-20241022", prompt_tokens=10_000, completion_tokens=1_000)
    assert cost is not None
    # 10000 * 3 / 1000000 = 0.03
    # 1000 * 15 / 1000000 = 0.015
    # Total = 0.045
    assert cost == Decimal("0.045")


@pytest.mark.ai_native_usage
def test_local_model_cost_is_unknown_without_metering_or_host_pricing():
    """A self-hosted model has no known cost without metering host resources."""
    cost = calculate_cost_usd("llama3", prompt_tokens=50_000, completion_tokens=5_000)
    assert cost is None


@pytest.mark.asyncio
@pytest.mark.ai_native_usage
async def test_record_ai_usage_idempotency(db_session, seed_project, seed_user):
    """T10: Multiple writes with same call_id do not double-count."""
    call_id = f"call-{uuid.uuid4().hex}"
    pid = seed_project.id
    uid = seed_user.id

    # 1. First record
    dup1, rec1 = await record_ai_usage(
        db_session,
        call_id=call_id,
        project_id=pid,
        task_type="sdlc",
        provider="anthropic",
        model="claude-3-5-sonnet",
        prompt_tokens=1500,
        completion_tokens=400,
        user_id=uid,
    )
    assert dup1 is False
    assert rec1.total_tokens == 1900
    assert rec1.cost_usd is not None

    # 2. Duplicate record with same call_id
    dup2, rec2 = await record_ai_usage(
        db_session,
        call_id=call_id,
        project_id=pid,
        task_type="sdlc",
        provider="anthropic",
        model="claude-3-5-sonnet",
        prompt_tokens=1500,
        completion_tokens=400,
        user_id=uid,
    )
    assert dup2 is True
    assert rec2.id == rec1.id

    # Verify only 1 row exists in DB
    result = await db_session.execute(
        select(AIUsageRecord).where(AIUsageRecord.call_id == call_id)
    )
    assert len(list(result.scalars().all())) == 1


@pytest.mark.ai_native_usage
@pytest.mark.asyncio
async def test_reused_call_id_with_different_attribution_is_rejected(
    db_session, seed_project, seed_user,
):
    from app.models.project import Project

    other_project = Project(
        name="Other project",
        key=f"O{uuid.uuid4().hex[:6].upper()}",
        owner_id=seed_user.id,
    )
    db_session.add(other_project)
    await db_session.flush()
    call_id = f"conflicting-call-{uuid.uuid4().hex}"
    data = {
        "call_id": call_id,
        "task_type": "agent",
        "provider": "openai",
        "model": "gpt-4o-mini",
        "prompt_tokens": 3,
        "completion_tokens": 4,
        "user_id": seed_user.id,
    }
    await record_ai_usage(db_session, project_id=seed_project.id, **data)

    with pytest.raises(ValueError, match="attribution"):
        await record_ai_usage(db_session, project_id=other_project.id, **data)


@pytest.mark.ai_native_usage
@pytest.mark.asyncio
async def test_unattributed_failed_call_keeps_unknown_usage_null(db_session):
    call_id = f"unknown-call-{uuid.uuid4().hex}"
    _duplicate, record = await record_ai_usage(
        db_session,
        call_id=call_id,
        project_id=None,
        task_type="legacy_ai",
        provider="openai",
        model="custom-model-without-price",
        prompt_tokens=None,
        completion_tokens=None,
        cached_tokens=None,
        total_tokens=None,
        outcome_status="error",
    )

    assert record.project_id is None
    assert record.prompt_tokens is None
    assert record.completion_tokens is None
    assert record.total_tokens is None
    assert record.cost_usd is None
    assert record.measurement_status == "unknown"
    assert record.allocation_status == "unallocated"
    assert record.outcome_status == "error"


@pytest.mark.ai_native_usage
def test_unknown_pricing_version_and_cached_tokens_do_not_report_cost():
    assert calculate_cost_usd(
        "gpt-4o-mini",
        prompt_tokens=100,
        completion_tokens=10,
        pricing_version="unknown-version",
    ) is None
    assert calculate_cost_usd(
        "gpt-4o-mini",
        prompt_tokens=100,
        completion_tokens=10,
        cached_tokens=50,
    ) is None
