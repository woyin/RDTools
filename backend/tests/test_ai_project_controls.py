"""Project-scoped AI feature switches, usage, and budget reservations."""

import uuid
from typing import cast

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.ai.budget import reserve_ai_budget, settle_ai_budget
from app.ai.providers.base import AIUsageContext, AIUsageObservation
from app.ai.usage import record_ai_usage
from app.models.ai_budget_reservation import AIBudgetReservation
from app.models.ai_usage import AIUsageRecord


async def _client(app_instance):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_instance), base_url="http://testserver"
    )


@pytest.mark.asyncio
async def test_project_feature_switch_is_enforced_and_usage_endpoint_lists_registry(
    app_client, seed_project
):
    async with await _client(app_client) as client:
        response = await client.put(
            f"/api/v1/projects/{seed_project.id}/ai-settings",
            json={
                "enabled_features": {"requirement.create": False},
                "monthly_token_budget": 12000,
                "monthly_budget_usd": None,
            },
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert any(
            feature["id"] == "requirement.create" and not feature["enabled"]
            for feature in payload["features"]
        )
        assert payload["budget"]["monthly_token_budget"] == 12000

        disabled = await client.post(
            "/api/v1/work-items/intake/drafts",
            json={"project_id": str(seed_project.id), "raw_text": "登录页支持单点登录"},
        )
    assert disabled.status_code == 403
    assert disabled.json()["detail"]["code"] == "ai_feature_disabled"


@pytest.mark.asyncio
async def test_ai_settings_reject_unknown_features_and_competing_budget_kinds(
    app_client, seed_project
):
    async with await _client(app_client) as client:
        unknown = await client.put(
            f"/api/v1/projects/{seed_project.id}/ai-settings",
            json={"enabled_features": {"not.registered": False}},
        )
        both_budgets = await client.put(
            f"/api/v1/projects/{seed_project.id}/ai-settings",
            json={
                "enabled_features": {},
                "monthly_token_budget": 1000,
                "monthly_budget_usd": "10.00",
            },
        )
    assert unknown.status_code == 422
    assert unknown.json()["detail"]["code"] == "ai_feature_not_registered"
    assert both_budgets.status_code == 422


@pytest.mark.asyncio
async def test_budget_reservation_prevents_parallel_overrun_and_settles_actual_usage(
    db_session, seed_project, monkeypatch
):
    seed_project.ai_settings = {
        "enabled_features": {},
        "monthly_token_budget": 5000,
        "monthly_budget_usd": None,
    }
    await db_session.flush()

    class ReuseSession:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr("app.ai.budget.async_session", lambda: ReuseSession())
    context = AIUsageContext(
        project_id=seed_project.id,
        user_id=seed_project.owner_id,
        task_type="intake_draft",
        feature_id="requirement.create",
        model_name="gpt-4o-mini",
    )
    reservation_id = await reserve_ai_budget(
        context, [{"role": "user", "content": "short text"}], {"max_tokens": 4000}
    )
    assert reservation_id is not None

    with pytest.raises(HTTPException) as over_budget:
        await reserve_ai_budget(
            context, [{"role": "user", "content": "short text"}], {"max_tokens": 1000}
        )
    assert over_budget.value.status_code == 429

    reservation = await db_session.get(AIBudgetReservation, reservation_id)
    assert reservation is not None
    observation = AIUsageObservation(
        call_id=f"budget-call-{uuid.uuid4().hex}",
        provider="openai",
        model="gpt-4o-mini",
        prompt_tokens=20,
        completion_tokens=80,
        total_tokens=100,
        cached_tokens=0,
        status="success",
        latency_ms=250,
    )
    _duplicate, record = await record_ai_usage(
        db_session,
        call_id=observation.call_id,
        project_id=seed_project.id,
        user_id=seed_project.owner_id,
        task_type=context.task_type,
        feature_id=context.feature_id,
        budget_reservation_id=reservation_id,
        provider=observation.provider,
        model=observation.model,
        prompt_tokens=observation.prompt_tokens,
        completion_tokens=observation.completion_tokens,
        cached_tokens=observation.cached_tokens,
        total_tokens=observation.total_tokens,
        latency_ms=observation.latency_ms,
    )
    await settle_ai_budget(db_session, reservation_id, observation, record)
    assert reservation.status == "settled"
    assert reservation.settled_tokens == 100

    usage = await db_session.scalar(
        select(AIUsageRecord).where(AIUsageRecord.call_id == observation.call_id)
    )
    assert usage is not None
    assert usage.feature_id == "requirement.create"
    assert usage.total_tokens == 100


@pytest.mark.asyncio
async def test_unknown_model_cannot_spend_usd_budget_without_token_fallback(
    db_session, seed_project, monkeypatch
):
    seed_project.ai_settings = {
        "enabled_features": {},
        "monthly_token_budget": None,
        "monthly_budget_usd": "20.00",
    }
    await db_session.flush()

    class ReuseSession:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr("app.ai.budget.async_session", lambda: ReuseSession())
    with pytest.raises(HTTPException) as unknown_price:
        await reserve_ai_budget(
            AIUsageContext(
                project_id=seed_project.id,
                feature_id="requirement.create",
                model_name="private-model-without-price",
            ),
            [{"role": "user", "content": "story"}],
            {"max_tokens": 1024},
        )
    assert unknown_price.value.status_code == 429
    detail = cast(dict[str, object], unknown_price.value.detail)
    assert detail["code"] == "ai_budget_requires_known_pricing"
