"""Durable, project-scoped AI automation draft rules."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from fastapi import HTTPException

from app.ai.drafts.schemas import AIDraftKind
from app.automations.ai_drafts import (
    enqueue_ai_automation,
    enqueue_work_item_automation,
    execute_ai_automation,
    validate_ai_automation_config,
)
from app.models.ai_draft import AIDraft
from app.models.automation import AutomationRun, AutomationRule
from app.models.execution_job import ExecutionJob
from app.models.work_item import WorkItem


async def _client(app_instance):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_instance), base_url="http://testserver"
    )


def _ai_rule(project_id, user_id, *, trigger="work_item_updated", is_active=True):
    kind = "weekly_report" if trigger == "weekly_schedule" else "requirement_refinement"
    return AutomationRule(
        project_id=project_id,
        name=f"AI rule {uuid.uuid4().hex[:8]}",
        trigger=trigger,
        action="generate_ai_draft",
        action_config=json.dumps({"kind": kind}),
        created_by_id=user_id,
        is_active=is_active,
    )


@pytest.mark.asyncio
async def test_ai_rule_creation_is_disabled_until_explicit_enable(app_client, seed_project, seed_user):
    async with await _client(app_client) as client:
        response = await client.post("/api/v1/automations/", json={
            "project_id": str(seed_project.id),
            "name": "按事项更新生成完善建议",
            "trigger": "work_item_updated",
            "action": "generate_ai_draft",
            "action_config": '{"kind":"requirement_refinement"}',
            "is_active": True,
        })
        assert response.status_code == 201, response.text
        created = response.json()
        assert created["is_active"] is False
        assert created["created_by_id"] == str(seed_user.id)
        enabled = await client.put(f"/api/v1/automations/{created['id']}", json={"is_active": True})
        assert enabled.status_code == 200, enabled.text
        assert enabled.json()["is_active"] is True


@pytest.mark.asyncio
async def test_ai_rule_config_is_bound_to_trigger_and_draft_kind(app_client, seed_project):
    with pytest.raises(HTTPException):
        validate_ai_automation_config(
            "weekly_schedule", "generate_ai_draft", '{"kind":"requirement_refinement"}'
        )
    async with await _client(app_client) as client:
        response = await client.post("/api/v1/automations/", json={
            "project_id": str(seed_project.id),
            "name": "错误配置",
            "trigger": "work_item_created",
            "action": "generate_ai_draft",
            "action_config": '{"kind":"weekly_report"}',
        })
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_work_item_source_queues_once_per_rule_version_and_revision(
    db_session, seed_project, seed_user,
):
    rule = _ai_rule(seed_project.id, seed_user.id)
    item = WorkItem(
        project_id=seed_project.id,
        number=1,
        title="需要完善的登录流程",
        description="支持企业单点登录。",
        revision=7,
    )
    db_session.add_all([rule, item])
    await db_session.flush()

    first = await enqueue_work_item_automation(
        db_session,
        project_id=seed_project.id,
        work_item_id=item.id,
        revision=item.revision,
        trigger="work_item_updated",
        entrypoint="http",
    )
    duplicate = await enqueue_work_item_automation(
        db_session,
        project_id=seed_project.id,
        work_item_id=item.id,
        revision=item.revision,
        trigger="work_item_updated",
        entrypoint="http",
    )
    adopted = await enqueue_work_item_automation(
        db_session,
        project_id=seed_project.id,
        work_item_id=item.id,
        revision=item.revision + 1,
        trigger="work_item_updated",
        entrypoint="ai_requirement_refinement",
    )
    jobs = list((await db_session.scalars(select(ExecutionJob))).all())
    runs = list((await db_session.scalars(select(AutomationRun))).all())
    assert (first, duplicate, adopted) == (1, 0, 0)
    assert len(jobs) == len(runs) == 1
    assert jobs[0].payload["source_revision"] == 7
    assert runs[0].status == "pending"
    assert "需要完善的登录流程" not in (runs[0].event_payload or "")


@pytest.mark.asyncio
async def test_execution_rechecks_feature_switch_and_source_revision(
    db_session, seed_project, seed_user, monkeypatch,
):
    from app.models.work_item import WorkItem

    rule = _ai_rule(seed_project.id, seed_user.id)
    item = WorkItem(
        project_id=seed_project.id,
        number=2,
        title="当前事项",
        revision=8,
    )
    db_session.add_all([rule, item])
    await db_session.flush()
    await enqueue_ai_automation(
        db_session,
        rule=rule,
        trigger="work_item_updated",
        source_ref=f"work_item:{item.id}",
        source_revision=7,
        dedupe_key=f"{rule.id}:{rule.version}:work_item_updated:{item.id}:7",
    )
    job = await db_session.scalar(select(ExecutionJob))
    assert job is not None
    monkeypatch.setattr("app.automations.ai_drafts.ai_status", lambda: {"configured": True})

    run = await execute_ai_automation(db_session, job)
    assert run.status == "skipped"
    assert run.error_code == "automation_source_changed"
    assert run.draft_id is None

    seed_project.ai_settings = {"enabled_features": {"requirement.refine": False}}
    item.revision = 7
    rule.version += 1
    await db_session.flush()
    # A new source/revision job binds to the live rule version; disabled
    # project features are rejected before any provider can be constructed.
    await enqueue_ai_automation(
        db_session,
        rule=rule,
        trigger="work_item_updated",
        source_ref=f"work_item:{item.id}",
        source_revision=7,
        dedupe_key=f"{rule.id}:{rule.version}:work_item_updated:{item.id}:7",
    )
    second_job = list((await db_session.scalars(select(ExecutionJob).order_by(ExecutionJob.created_at))).all())[-1]
    second_run = await execute_ai_automation(db_session, second_job)
    assert second_run.status == "skipped"
    assert second_run.error_code == "automation_authorization_changed"


@pytest.mark.asyncio
async def test_successful_automation_creates_only_a_pending_draft(
    db_session, seed_project, seed_user, monkeypatch,
):
    from app.ai.providers.e2e_stub import E2EStubProvider
    from app.work_items import ai_requirement_drafts

    rule = _ai_rule(seed_project.id, seed_user.id)
    item = WorkItem(
        project_id=seed_project.id,
        number=3,
        title="主题切换需要可验证",
        description="用户可切换应用主题。",
        revision=4,
    )
    db_session.add_all([rule, item])
    await db_session.flush()
    await enqueue_ai_automation(
        db_session,
        rule=rule,
        trigger="work_item_updated",
        source_ref=f"work_item:{item.id}",
        source_revision=4,
        dedupe_key=f"{rule.id}:{rule.version}:work_item_updated:{item.id}:4",
    )
    job = await db_session.scalar(select(ExecutionJob))
    assert job is not None
    monkeypatch.setattr("app.automations.ai_drafts.ai_status", lambda: {"configured": True})
    monkeypatch.setattr(
        "app.ai.service.get_ai_service",
        lambda: SimpleNamespace(provider=E2EStubProvider()),
    )

    async def fake_create_refinement(db, principal, item_id, *, ai_service, generation_model):
        draft = AIDraft(
            project_id=seed_project.id,
            kind=AIDraftKind.requirement_refinement.value,
            created_by=principal.user.id,
            payload_schema_version=1,
            payload={"suggestions": {"acceptance_criteria": {"value": "可验证", "certainty": "assumption", "reason": "测试"}}},
            source_ref=f"work_item:{item_id}",
            source_revision=4,
            generation_model=generation_model,
            prompt_version="requirement.refine.v1",
        )
        db.add(draft)
        await db.flush()
        return draft

    monkeypatch.setattr(ai_requirement_drafts, "create_refinement_draft", fake_create_refinement)
    run = await execute_ai_automation(db_session, job)
    assert run.status == "success"
    assert run.draft_id is not None
    draft = await db_session.get(AIDraft, run.draft_id)
    assert draft is not None
    assert draft.status == "pending"
    assert item.title == "主题切换需要可验证"
