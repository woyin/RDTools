"""Tests for T10: attributable AI usage and cost records."""

import uuid
from decimal import Decimal
import pytest
from sqlalchemy import select

from app.ai.pricing import calculate_cost_usd
from app.ai.usage import record_ai_usage
from app.models.ai_usage import AIUsageRecord


def test_pricing_calculator_calculates_exact_cost():
    """T10: Calculate cost with exact Decimal precision."""
    # 10,000 prompt tokens + 1,000 completion tokens on claude-3-5-sonnet ($3/M in, $15/M out)
    cost = calculate_cost_usd("claude-3-5-sonnet-20241022", prompt_tokens=10_000, completion_tokens=1_000)
    assert cost is not None
    # 10000 * 3 / 1000000 = 0.03
    # 1000 * 15 / 1000000 = 0.015
    # Total = 0.045
    assert cost == Decimal("0.045")


def test_local_model_cost_is_unknown_without_metering_or_host_pricing():
    """A self-hosted model has no known cost without metering host resources."""
    cost = calculate_cost_usd("llama3", prompt_tokens=50_000, completion_tokens=5_000)
    assert cost is None


@pytest.mark.asyncio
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
