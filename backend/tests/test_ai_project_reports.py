"""Project report drafts keep numbers authoritative and publication explicit."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import date
import uuid

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai.providers.base import AIProvider
from app.ai.report_drafts import (
    narrative_placeholder_values,
    render_narrative_text,
    validate_report_narrative_text,
)
from app.ai.service import AIService, get_ai_service
from app.main import app
from app.models.ai_draft import AIDraft
from app.models.execution_job import ExecutionJob, ExecutionJobStatus
from app.models.project_report import ProjectReport
from app.models.work_item import WorkItem


class _SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


class _SessionFactory:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return _SessionContext(self.session)


async def _run_report_worker(db_session):
    """Drive one worker poll so the enqueued report draft job executes."""
    from app.execution.worker import run_worker_poll_once

    return await run_worker_poll_once(_SessionFactory(db_session), "report-worker")


async def _job_error(db_session):
    job = (await db_session.execute(select(ExecutionJob))).scalar_one()
    return job.status, job.error_code, job.error_detail


class ReportProvider(AIProvider):
    def __init__(self, report: dict | None = None, response: str = "项目工作正在推进"):
        self.report = report or {
            "summary": "项目交付保持清晰，团队围绕已确认目标协作。",
            "highlights": [],
            "risks": [],
            "next_steps": [],
        }
        self.response = response
        self.calls: list[list[dict[str, str]]] = []

    async def chat_completion(self, messages, **kwargs):
        self.calls.append(messages)
        if self.response:
            return self.response
        content = json.loads(messages[-1]["content"])
        references = content["citation_reference_items"]
        if references:
            self.report["highlights"] = [{
                "text": "关键事项持续向预期方向推进。",
                "work_item_ids": [references[0]["id"]],
            }]
        return json.dumps(self.report, ensure_ascii=False)

    async def stream_completion(self, messages, **kwargs):
        yield await self.chat_completion(messages, **kwargs)


class SequencedProvider(ReportProvider):
    """Replays ``responses`` in order; the final response repeats once exhausted."""

    def __init__(self, responses: list[str]):
        super().__init__(response="")
        self.responses = responses

    async def chat_completion(self, messages, **kwargs):
        self.calls.append(messages)
        if len(self.responses) > 1:
            return self.responses.pop(0)
        return self.responses[0]


async def _client(app_client):
    return AsyncClient(transport=ASGITransport(app=app_client), base_url="http://test")


@pytest.mark.asyncio
async def test_report_numbers_are_authoritative_and_publish_requires_decision(
    db_session, app_client, seed_project, seed_user, monkeypatch,
):
    item = WorkItem(
        project_id=seed_project.id,
        number=1,
        title="Fix the checkout timeout",
        type="story",
        status="in_progress",
        owner_id=seed_user.id,
    )
    db_session.add(item)
    await db_session.flush()
    await db_session.refresh(item)
    provider = ReportProvider(report={
        "summary": "本期可见事项 {{metrics.visible_work_item_count}} 项，实际工时 {{metrics.work_hours.actual_hours}} 小时。",
        "highlights": [],
        "risks": [],
        "next_steps": [],
    }, response="")
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    monkeypatch.setattr(
        "app.ai.service.AIService", lambda: AIService(provider=provider)
    )

    async with await _client(app_client) as client:
        generated = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": str(seed_project.id),
                "report_type": "daily",
                "date_from": date.today().isoformat(),
                "date_to": date.today().isoformat(),
            },
        )
        assert generated.status_code == 202, generated.text
        task = generated.json()
        assert task["status"] == "queued"
        assert task["draft_id"] is None

        assert await _run_report_worker(db_session) == 1

        draft = (await db_session.execute(select(AIDraft))).scalar_one()
        assert draft.status == "pending"
        assert draft.payload["metrics"]["visible_work_item_count"] == 1
        assert draft.payload["metrics"]["work_hours"]["actual_hours"] == 0
        assert draft.payload["narrative"]["highlights"][0]["work_item_ids"] == [str(item.id)]
        assert await db_session.scalar(select(ProjectReport.id)) is None

        status = await client.get(
            f"/api/v1/ai/project-reports/drafts/tasks/{task['task_id']}",
            params={"project_id": str(seed_project.id)},
        )
        assert status.status_code == 200, status.text
        assert status.json()["status"] == "succeeded"
        assert status.json()["draft_id"] == str(draft.id)

        published = await client.post(
            f"/api/v1/ai/project-reports/drafts/{draft.id}/decision",
            json={
                "decision": "accept",
                "expected_revision": draft.revision,
                "operation_id": str(uuid.uuid4()),
            },
        )
        assert published.status_code == 200, published.text
        assert len(published.json()["created"]) == 1
        history = await client.get(
            "/api/v1/ai/project-reports", params={"project_id": str(seed_project.id)}
        )
        management = await client.get(
            f"/api/v1/reports/projects/{seed_project.id}/management",
            params={"date_from": date.today().isoformat(), "date_to": date.today().isoformat()},
        )

    assert history.status_code == 200
    assert len(history.json()) == 1
    published_report = history.json()[0]
    assert published_report["metrics"]["work_hours"]["actual_hours"] == 0
    # The published report keeps the template AND the rendered text, and the
    # rendered numbers are byte-identical to the management report snapshot.
    assert "{{metrics.visible_work_item_count}}" in published_report["narrative"]["summary"]
    assert management.status_code == 200, management.text
    authoritative = management.json()["visible_work_item_count"]
    assert published_report["narrative"]["rendered"]["summary"] == (
        f"本期可见事项 {authoritative} 项，实际工时 0 小时。"
    )
    assert published_report["narrative"]["placeholders"]["metrics.visible_work_item_count"] == {
        "value": str(authoritative),
        "source": "management 接口字段 metrics.visible_work_item_count",
    }
    assert provider.calls
    prompt_context = json.loads(provider.calls[0][-1]["content"])
    assert prompt_context["aggregate_metrics"]["visible_work_item_count"] == 1


@pytest.mark.asyncio
async def test_numeric_claim_from_model_fails_after_one_repair_without_persisting(
    db_session, app_client, seed_project, monkeypatch,
):
    """R8-R01: a numeric claim is rejected, retried once, then fails explicitly."""
    bad = json.dumps({
        "summary": "今天完成 8 项工作。",
        "highlights": [], "risks": [], "next_steps": [],
    }, ensure_ascii=False)
    provider = SequencedProvider([bad])
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    monkeypatch.setattr(
        "app.ai.service.AIService", lambda: AIService(provider=provider)
    )

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": str(seed_project.id),
                "report_type": "daily",
                "date_from": date.today().isoformat(),
                "date_to": date.today().isoformat(),
            },
        )
        assert response.status_code == 202, response.text
        assert await _run_report_worker(db_session) == 1

    status, error_code, _ = await _job_error(db_session)
    assert status == ExecutionJobStatus.failed.value
    assert error_code == "ai_invalid_project_report_narrative"
    assert await db_session.scalar(select(AIDraft.id)) is None
    assert len(provider.calls) == 2  # initial + one repair, then give up


@pytest.mark.parametrize("text", [
    "共 12 个事项需要推进。",       # ASCII digits
    "完成率 75%。",                   # full-width/ASCII digits
    "十二个事项需要推进。",           # two adjacent CJK numerals spell a number
    "三个阻塞项需要处理。",           # numeral + measure word
    "两位负责人尚未指定。",           # 两 + measure word
    "实际工时为零小时。",             # numeral + measure word
])
def test_numeric_prose_is_rejected(text):
    """R6-R01: fabricated or restated metrics never reach the narrative."""
    with pytest.raises(HTTPException) as excinfo:
        validate_report_narrative_text(text, field="summary")
    assert excinfo.value.status_code == 422
    assert excinfo.value.detail["code"] == "report_narrative_must_not_contain_metrics"


@pytest.mark.parametrize("text", [
    "事项整体处于待办与进行中两种状态。",                       # 两 as "both", not a count
    "进行中的事项覆盖需求与缺陷两类。",                         # 两类 likewise
    "实际工时为零，历史曲线未生成。",                           # 零 as "none"
    "全部事项均未纳入计划安排。",
    "多个缺陷事项已进入进行中状态，工作正在推进。",
    "无逾期、无阻塞事项，亦无期内活动记录。",
    "本期没有任何已完成事项。",
])
def test_ordinary_prose_without_metrics_is_accepted(text):
    """R6-R01 root cause: the old rule rejected these and 502'd valid reports."""
    assert validate_report_narrative_text(text, field="summary") == text


def test_placeholder_tokens_are_accepted_and_bare_numbers_are_not():
    """R8-R01: metrics may be referenced through placeholders, never as literals."""
    values = {"metrics.work_hours.actual_hours": 0.0, "period.start": "2026-09-30"}
    text = "本期实际工时 {{metrics.work_hours.actual_hours}} 小时，自 {{period.start}} 起。"
    assert validate_report_narrative_text(text, field="summary", render_values=values) == text
    with pytest.raises(HTTPException) as excinfo:
        validate_report_narrative_text("本期实际工时为零小时。", field="summary", render_values=values)
    assert excinfo.value.detail["reason"] == "unverified_number"
    assert excinfo.value.detail["message"].startswith("生成内容包含未经核实的数字")
    # The detail quotes the offending fragment, so a reviewer can see what was
    # rejected and the repair attempt has something concrete to fix.
    assert "为零小时" in excinfo.value.detail["message"]


def test_unknown_placeholder_is_rejected():
    """R8-R01: a placeholder the server cannot resolve is never accepted."""
    values = {"metrics.visible_work_item_count": 3}
    with pytest.raises(HTTPException) as excinfo:
        validate_report_narrative_text("共计 {{metrics.nope}} 项。", field="summary", render_values=values)
    assert excinfo.value.detail["code"] == "report_narrative_must_not_contain_metrics"
    assert excinfo.value.detail["reason"] == "unknown_placeholder"
    assert "未知的指标占位符" in excinfo.value.detail["message"]
    # Without a render context nothing resolves, so even a well-formed key fails.
    with pytest.raises(HTTPException):
        validate_report_narrative_text("共计 {{metrics.visible_work_item_count}} 项。", field="summary")


def test_placeholder_catalog_and_render_values_cover_metrics_and_period():
    """The catalog handed to the model is exactly what the renderer resolves."""
    from app.ai.report_drafts import (
        narrative_placeholder_values,
        placeholder_catalog,
        render_narrative_text,
    )

    metrics = {
        "visible_work_item_count": 3,
        "work_hours": {"actual_hours": 1.5},
        "defects": {"by_priority": {"p1": 2}},
        "warnings": ["ignored"],
        "activity_events": [{"work_item_id": "a"}, {"work_item_id": "a"}],
    }
    values = narrative_placeholder_values(
        report_type="weekly", date_from="2026-09-30", date_to="2026-10-06",
        as_of="2026-10-06", metrics=metrics,
        activity_events=metrics["activity_events"],
    )
    drawn = render_narrative_text(
        "{{period.start}} 至 {{period.end}} 共 {{metrics.visible_work_item_count}} 项，"
        "工时 {{metrics.work_hours.actual_hours}} 小时，P1 {{metrics.defects.by_priority.p1}} 个。",
        values=values,
    )
    assert drawn == "2026-09-30 至 2026-10-06 共 3 项，工时 1.5 小时，P1 2 个。"
    catalog = placeholder_catalog(values)
    assert catalog["metrics.visible_work_item_count"].startswith("management 接口字段")
    assert catalog["period.start"] == "报告期开始日期"
    assert "metrics.warnings" not in catalog
    assert "metrics.activity_events" not in values
    # Every placeholder family maps to the management report, so a rendered
    # number can always be checked against it (acceptance criterion).
    assert not any(key.startswith("activity.") for key in values)


@pytest.mark.asyncio
async def test_generated_placeholder_narrative_is_rendered_from_metrics(
    db_session, app_client, seed_project, seed_user, monkeypatch,
):
    """R8-R01: the draft stores tokens and the server renders the real numbers."""
    item = WorkItem(
        project_id=seed_project.id, number=71, title="Ship the report renderer",
        type="story", status="in_progress", owner_id=seed_user.id,
    )
    db_session.add(item)
    await db_session.flush()
    await db_session.refresh(item)
    provider = ReportProvider(response=json.dumps({
        "summary": "本期可见事项 {{metrics.visible_work_item_count}} 项，实际工时 {{metrics.work_hours.actual_hours}} 小时。",
        "highlights": [], "risks": [], "next_steps": [],
    }, ensure_ascii=False))
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    monkeypatch.setattr("app.ai.service.AIService", lambda: AIService(provider=provider))

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": str(seed_project.id),
                "report_type": "daily",
                "date_from": date.today().isoformat(),
                "date_to": date.today().isoformat(),
            },
        )
        assert response.status_code == 202, response.text
        assert await _run_report_worker(db_session) == 1

    draft = (await db_session.execute(select(AIDraft))).scalar_one()
    narrative = draft.payload["narrative"]
    count = draft.payload["metrics"]["visible_work_item_count"]
    assert "{{metrics.visible_work_item_count}}" in narrative["summary"]
    assert narrative["rendered"]["summary"] == (
        f"本期可见事项 {count} 项，实际工时 0 小时。"
    )
    assert narrative["attempts"][-1]["outcome"] == "succeeded"
    # The catalog the model was given names the metric behind every placeholder.
    prompt_context = json.loads(provider.calls[0][-1]["content"])
    assert prompt_context["placeholder_catalog"]["metrics.visible_work_item_count"]


@pytest.mark.asyncio
async def test_unverified_number_triggers_one_repair_then_succeeds(
    db_session, app_client, seed_project, monkeypatch,
):
    """Item 3: at most one automatic repair, and the retry is recorded."""
    bad = json.dumps({"summary": "今天完成 8 项工作。", "highlights": [], "risks": [], "next_steps": []}, ensure_ascii=False)
    good = json.dumps({
        "summary": "本期可见事项 {{metrics.visible_work_item_count}} 项。",
        "highlights": [], "risks": [], "next_steps": [],
    }, ensure_ascii=False)
    provider = SequencedProvider([bad, good])
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    monkeypatch.setattr("app.ai.service.AIService", lambda: AIService(provider=provider))

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": str(seed_project.id), "report_type": "daily",
                "date_from": date.today().isoformat(), "date_to": date.today().isoformat(),
            },
        )
        assert response.status_code == 202, response.text
        task_id = response.json()["task_id"]
        assert await _run_report_worker(db_session) == 1
        status = await client.get(
            f"/api/v1/ai/project-reports/drafts/tasks/{task_id}",
            params={"project_id": str(seed_project.id)},
        )

    assert status.status_code == 200, status.text
    body = status.json()
    assert body["status"] == "succeeded"
    assert body["attempt_count"] == 2
    reasons = [row["reason"] for row in body["attempts"]]
    assert reasons[0] == "initial"
    assert "未经核实" in reasons[1]
    assert len(provider.calls) == 2
    # The repair request carries the rejection reason back to the model.
    repair_prompt = json.loads(provider.calls[1][-1]["content"])
    assert repair_prompt["repair"]["previous_attempt_rejected"] is True


@pytest.mark.asyncio
async def test_failed_report_shows_real_reason_not_http_502(
    db_session, app_client, seed_project, seed_user, monkeypatch,
):
    """R8-W01: a validation rejection must not read as an upstream 502."""
    bad = json.dumps({"summary": "今天完成 8 项工作。", "highlights": [], "risks": [], "next_steps": []}, ensure_ascii=False)
    provider = SequencedProvider([bad])
    project_id = str(seed_project.id)
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    monkeypatch.setattr("app.ai.service.AIService", lambda: AIService(provider=provider))

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": project_id, "report_type": "daily",
                "date_from": date.today().isoformat(), "date_to": date.today().isoformat(),
            },
        )
        assert response.status_code == 202, response.text
        task_id = response.json()["task_id"]
        assert await _run_report_worker(db_session) == 1
        # The worker's failure path rolls back its transaction, which expires the
        # ORM objects this shared test session holds; refresh them so the follow-up
        # request's sync permission check does not lazy-load outside a greenlet.
        await db_session.refresh(seed_project)
        await db_session.refresh(seed_user)
        status = await client.get(
            f"/api/v1/ai/project-reports/drafts/tasks/{task_id}",
            params={"project_id": project_id},
        )

    body = status.json()
    assert body["status"] == "failed"
    assert body["error_code"] == "ai_invalid_project_report_narrative"
    assert "未经核实的数字" in body["error_detail"]
    assert "HTTP 502" not in body["error_detail"]
    assert len(provider.calls) == 2  # initial + one repair
    job = (
        await db_session.execute(
            select(ExecutionJob).execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert job.payload["attempt_count"] == 2
    assert all(row["outcome"] == "rejected" for row in job.payload["attempts"])


@pytest.mark.asyncio
async def test_edited_placeholder_narrative_is_revalidated_and_rendered(
    db_session, app_client, seed_project, seed_user, monkeypatch,
):
    """The review editor saves tokens; the server re-renders and re-validates."""
    item = WorkItem(
        project_id=seed_project.id, number=72, title="Edit the narrative",
        type="story", status="in_progress", owner_id=seed_user.id,
    )
    db_session.add(item)
    await db_session.flush()
    await db_session.refresh(item)
    provider = ReportProvider(response="")
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    monkeypatch.setattr("app.ai.service.AIService", lambda: AIService(provider=provider))

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": str(seed_project.id), "report_type": "daily",
                "date_from": date.today().isoformat(), "date_to": date.today().isoformat(),
            },
        )
        assert response.status_code == 202, response.text
        assert await _run_report_worker(db_session) == 1
        draft = (await db_session.execute(select(AIDraft))).scalar_one()
        draft_id = str(draft.id)
        revision = draft.revision

        rejected = await client.put(
            f"/api/v1/ai/project-reports/drafts/{draft_id}",
            json={
                "expected_revision": revision,
                "summary": "本期可见事项为 3 项。",
                "highlights": [], "risks": [], "next_steps": [],
            },
        )
        assert rejected.status_code == 422, rejected.text
        assert rejected.json()["detail"]["reason"] == "unverified_number"

        saved = await client.put(
            f"/api/v1/ai/project-reports/drafts/{draft_id}",
            json={
                "expected_revision": revision,
                "summary": "本期 {{metrics.visible_work_item_count}} 项，实际工时 {{metrics.work_hours.actual_hours}} 小时。",
                "highlights": [], "risks": [], "next_steps": [],
            },
        )

    assert saved.status_code == 200, saved.text
    narrative = saved.json()["payload"]["narrative"]
    count = saved.json()["payload"]["metrics"]["visible_work_item_count"]
    assert narrative["summary"].startswith("本期 {{metrics.visible_work_item_count}}")
    assert narrative["rendered"]["summary"] == f"本期 {count} 项，实际工时 0 小时。"


@pytest.mark.asyncio
async def test_repair_attempt_stays_inside_the_total_task_budget(monkeypatch):
    """Item 3: the repair call gets only what is left of the 180-second budget."""
    from app.reports.draft_jobs import ReportDraftJobError, _generate_narrative_or_raise

    recorded: list[int] = []
    calls = {"count": 0, "always_reject": False}

    async def fake_generate(provider, **kwargs):
        calls["count"] += 1
        recorded.append(kwargs["timeout_seconds"])
        if calls["count"] == 1 or calls["always_reject"]:
            raise HTTPException(
                status_code=502,
                detail={
                    "code": "ai_invalid_project_report_narrative",
                    "reason": "unverified_number",
                    "message": "生成内容包含未经核实的数字，已拒绝",
                },
            )
        return {"summary": "占位 {{period.start}}", "highlights": [], "risks": [], "next_steps": []}

    monkeypatch.setattr(
        "app.ai.report_drafts.generate_report_narrative", fake_generate
    )
    narrative = await _generate_narrative_or_raise(
        object(),
        report_type="daily",
        report_from=date(2026, 10, 5),
        report_to=date(2026, 10, 5),
        metrics={},
        references=[],
        activity_events=[],
        timeout_seconds=60,
        as_of=date(2026, 10, 5),
        max_attempts=2,
        render_values={},
        deadline=time.monotonic() + 5,
    )
    assert calls["count"] == 2
    # Neither attempt may outlive the shared budget window.
    assert recorded and all(seconds <= 5 for seconds in recorded)
    assert [row["outcome"] for row in narrative["attempts"]] == ["rejected", "succeeded"]

    # An exhausted budget still leaves every attempt a positive timeout.
    recorded.clear()
    calls["count"] = 0
    calls["always_reject"] = True
    with pytest.raises(ReportDraftJobError) as failure:
        await _generate_narrative_or_raise(
            object(),
            report_type="daily",
            report_from=date(2026, 10, 5),
            report_to=date(2026, 10, 5),
            metrics={},
            references=[],
            activity_events=[],
            timeout_seconds=60,
            max_attempts=2,
            deadline=time.monotonic() - 10,
        )
    assert recorded and all(seconds >= 1 for seconds in recorded)
    assert len(failure.value.attempts) == 2


class SlowProvider(ReportProvider):
    async def chat_completion(self, messages, **kwargs):
        self.calls.append(messages)
        await asyncio.sleep(30)
        return json.dumps(self.report, ensure_ascii=False)


class FailingProvider(ReportProvider):
    async def chat_completion(self, messages, **kwargs):
        self.calls.append(messages)
        raise RuntimeError("upstream provider exploded")


@pytest.mark.asyncio
async def test_slow_provider_fails_fast_with_timeout_code(
    db_session, app_client, seed_project, monkeypatch,
):
    """R4-G01: a slow upstream must produce an explicit timeout, not a hang."""
    from app.core import config as config_module

    settings = config_module.get_settings().model_copy(deep=True)
    settings.ai.draft_timeout_seconds = 1
    monkeypatch.setattr(config_module, "get_settings", lambda: settings)
    provider = SlowProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    monkeypatch.setattr(
        "app.ai.service.AIService", lambda: AIService(provider=provider)
    )

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": str(seed_project.id),
                "report_type": "daily",
                "date_from": date.today().isoformat(),
                "date_to": date.today().isoformat(),
            },
        )
        assert response.status_code == 202, response.text
        assert await _run_report_worker(db_session) == 1

    assert provider.calls, "provider should have been invoked"
    status, error_code, _ = await _job_error(db_session)
    assert status == ExecutionJobStatus.failed.value
    assert error_code == "ai_report_draft_timeout"
    assert await db_session.scalar(select(AIDraft.id)) is None


@pytest.mark.asyncio
async def test_erroring_provider_returns_explicit_upstream_code(
    db_session, app_client, seed_project, monkeypatch,
):
    """R4-G01: an upstream exception must surface a clear error code."""
    provider = FailingProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    monkeypatch.setattr(
        "app.ai.service.AIService", lambda: AIService(provider=provider)
    )

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": str(seed_project.id),
                "report_type": "daily",
                "date_from": date.today().isoformat(),
                "date_to": date.today().isoformat(),
            },
        )
        assert response.status_code == 202, response.text
        assert await _run_report_worker(db_session) == 1

    status, error_code, _ = await _job_error(db_session)
    assert status == ExecutionJobStatus.failed.value
    assert error_code == "ai_report_draft_upstream_error"
    assert await db_session.scalar(select(AIDraft.id)) is None


@pytest.mark.asyncio
async def test_queued_report_task_can_be_cancelled(
    db_session, app_client, seed_project,
):
    """JR-AI08: a queued task is cancelled outright before a worker claims it."""
    provider = SlowProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": str(seed_project.id),
                "report_type": "daily",
                "date_from": date.today().isoformat(),
                "date_to": date.today().isoformat(),
            },
        )
        assert response.status_code == 202, response.text
        task_id = response.json()["task_id"]

        cancelled = await client.post(
            f"/api/v1/ai/project-reports/drafts/tasks/{task_id}/cancel",
            params={"project_id": str(seed_project.id)},
        )
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["status"] == "cancelled"

        assert await _run_report_worker(db_session) == 0

    status, error_code, _ = await _job_error(db_session)
    assert status == ExecutionJobStatus.cancelled.value
    assert await db_session.scalar(select(AIDraft.id)) is None
    assert provider.calls == []


@pytest.mark.asyncio
async def test_report_feature_disabled_blocks_provider_call(
    app_client, seed_project,
):
    seed_project.ai_settings = {"enabled_features": {"report.draft": False}}
    provider = ReportProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": str(seed_project.id),
                "report_type": "daily",
                "date_from": date.today().isoformat(),
                "date_to": date.today().isoformat(),
            },
        )

    assert response.status_code == 403
    assert provider.calls == []


@pytest.mark.asyncio
async def test_project_assistant_requires_enabled_project_scope(
    app_client, seed_project,
):
    seed_project.ai_settings = {"enabled_features": {"assistant": False}}
    provider = ReportProvider(response="不应被调用")
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/chat",
            json={
                "project_id": str(seed_project.id),
                "messages": [{"role": "user", "content": "总结这个项目"}],
            },
        )

    assert response.status_code == 403
    assert provider.calls == []


@pytest.mark.asyncio
async def test_assistant_citations_are_resolved_and_scoped_to_real_project_items(
    db_session, app_client, seed_project, seed_user,
):
    item = WorkItem(
        project_id=seed_project.id,
        number=42,
        title="Restore account access",
        status="in_progress",
        owner_id=seed_user.id,
    )
    db_session.add(item)
    await db_session.flush()

    provider = ReportProvider(response=f"查看 {seed_project.key}-42 的事项详情。")
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/chat",
            json={
                "project_id": str(seed_project.id),
                "messages": [{"role": "user", "content": "有哪些事项需要关注？"}],
            },
        )
    assert response.status_code == 200
    assert response.json()["citations"] == [{
        "work_item_id": str(item.id),
        "key": f"{seed_project.key}-42",
        "title": item.title,
    }]

    provider.response = f"请检查 {seed_project.key}-9999。"
    async with await _client(app_client) as client:
        hallucinated = await client.post(
            "/api/v1/ai/chat",
            json={
                "project_id": str(seed_project.id),
                "messages": [{"role": "user", "content": "总结一下"}],
            },
        )
    assert hallucinated.status_code == 502


@pytest.mark.asyncio
async def test_assistant_rql_tool_uses_project_and_item_visibility_scope(
    db_session, app_client, seed_project, seed_user,
):
    visible_item = WorkItem(
        project_id=seed_project.id,
        number=17,
        title="Investigate session timeout",
        status="in_progress",
        owner_id=seed_user.id,
    )
    db_session.add(visible_item)
    await db_session.flush()
    provider = SequencedProvider([
        json.dumps({
            "tool": "search_work_items",
            "arguments": {"rql": 'status = "in_progress"'},
        }),
        f"我找到 {seed_project.key}-17。",
    ])
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/chat",
            json={
                "project_id": str(seed_project.id),
                "messages": [{"role": "user", "content": "找出进行中的事项"}],
            },
        )

    assert response.status_code == 200, response.text
    assert len(provider.calls) == 2
    tool_message = provider.calls[1][-1]["content"]
    assert '"key": "' + seed_project.key + '-17"' in tool_message
    assert response.json()["citations"][0]["work_item_id"] == str(visible_item.id)


def test_citation_catalog_hides_titles_and_keys_from_the_model():
    """R8-R01: the model cannot repeat a number it was never shown.

    Work-item titles and keys contain digits ("R8P651EB-42", "修复登录问题 2").
    The prompt keeps the id the citation rule needs plus a descriptive label, so
    the model has nothing numeric to copy into the narrative.
    """
    from app.ai.report_drafts import report_narrative_prompt

    references = [
        {
            "id": "11111111-1111-1111-1111-111111111111",
            "key": "R8P651EB-42",
            "title": "修复登录问题 2：密码重置",
            "type": "bug",
            "status": "in_progress",
            "priority": "high",
            "description": "登录超时 30 秒后失败，需要重试 3 次。",
            "owner_id": None,
            "due_date": None,
            "story_points": 2,
        }
    ]
    prompt = report_narrative_prompt(
        report_type="daily",
        date_from="2026-10-06",
        date_to="2026-10-06",
        metrics={"visible_work_item_count": 1, "as_of": "2026-10-06"},
        references=references,
        activity_events=[],
    )
    serialized = json.dumps(prompt, ensure_ascii=False)
    assert "R8P651EB-42" not in serialized
    assert "修复登录问题" not in serialized
    assert "30 秒" not in serialized
    item = prompt["citation_reference_items"][0]
    assert item["id"] == "11111111-1111-1111-1111-111111111111"
    assert item["description"] == "进行中缺陷"
    # Only the description survives, with its numbers stripped.
    assert item["summary"] == "登录超时 秒后失败，需要重试 次。"


def test_narrative_validation_covers_empty_periods_and_cross_month_dates():
    """R8-R01 acceptance cases: no-activity text, cross-month and unknown tokens."""
    # A week that straddles a month boundary renders both bounds verbatim.
    values = narrative_placeholder_values(
        report_type="weekly",
        date_from="2026-09-30",
        date_to="2026-10-06",
        as_of="2026-10-06",
        metrics={"visible_work_item_count": 0, "work_hours": {"actual_hours": 0.0}},
        activity_events=[],
    )
    drawn = render_narrative_text(
        "报告期 {{period.start}} 至 {{period.end}}，实际工时 "
        "{{metrics.work_hours.actual_hours}} 小时。",
        values=values,
    )
    assert drawn == "报告期 2026-09-30 至 2026-10-06，实际工时 0 小时。"
    assert validate_report_narrative_text(
        "报告期 {{period.start}} 至 {{period.end}}，实际工时 "
        "{{metrics.work_hours.actual_hours}} 小时。",
        field="summary", render_values=values,
    )

    # The designated empty-period text carries no number at all.
    assert validate_report_narrative_text(
        "暂无可报告的事项", field="summary", render_values=values,
    ) == "暂无可报告的事项"

    # A malformed token is treated as unknown, like a key that does not resolve.
    with pytest.raises(HTTPException) as excinfo:
        validate_report_narrative_text(
            "本期 {{metrics.visible_work_item_count} 项。", field="summary", render_values=values,
        )
    assert excinfo.value.detail["reason"] in {"unknown_placeholder", "unverified_number"}

    # A date written literally instead of through the period placeholder is a
    # bare number and must be refused.
    with pytest.raises(HTTPException) as excinfo:
        validate_report_narrative_text(
            "报告期 2026-09-30 至 2026-10-06。", field="summary", render_values=values,
        )
    assert excinfo.value.detail["reason"] == "unverified_number"
