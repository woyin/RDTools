"""Extra unit tests for metrics calculators.

Targets the calculation internals of dora, git_metrics, lead_time,
prediction, alerts, anomaly_detection and cache that are not exercised by
the existing router-level tests.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select

from app.metrics import anomaly_detection as anomaly_mod
from app.metrics import cache as cache_mod
from app.metrics.alerts import AlertEngine
from app.metrics.anomaly_detection import AnomalyDetector
from app.metrics.cache import MetricsCache
from app.metrics.dora import DORACalculator
from app.metrics.git_metrics import GitMetricsCalculator
from app.metrics.lead_time import LeadTimeCalculator
from app.metrics.prediction import PredictionEngine
from app.models.audit_log import AuditLog
from app.models.integration import Integration, IntegrationEvent, IntegrationEventType
from app.models.notification import Notification
from app.models.release import Release, ReleaseItem, ReleaseStatus
from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.team import ProjectMember
from app.models.work_item import WorkItem
from app.work_items.keys import allocate_work_item_number


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def _hours_ago(hours: float) -> datetime:
    return _now() - timedelta(hours=hours)


def _days_ago(days: float) -> datetime:
    return _now() - timedelta(days=days)


async def _add_work_item(db, project_id, **kwargs) -> WorkItem:
    kwargs.setdefault("title", "wi")
    item = WorkItem(project_id=project_id, **kwargs)
    db.add(item)
    await db.flush()
    return item


async def _add_issue(db, project_id, reporter_id, **kwargs) -> WorkItem:
    """JR-M06: the pre-merge Issue factory — now a bug-type work item."""
    kwargs.setdefault("type", "bug")
    kwargs.setdefault("title", "an issue")
    kwargs.setdefault("status", "needs_triage")
    issue = WorkItem(
        project_id=project_id,
        number=await allocate_work_item_number(db, project_id),
        reporter_id=reporter_id,
        **kwargs,
    )
    db.add(issue)
    await db.flush()
    return issue


async def _add_release(db, project_id, **kwargs) -> Release:
    kwargs.setdefault("name", "rel")
    kwargs.setdefault("version", f"1.{uuid.uuid4().hex[:6]}")
    release = Release(project_id=project_id, **kwargs)
    db.add(release)
    await db.flush()
    return release


async def _add_git_integration(db, project_id) -> Integration:
    integ = Integration(
        project_id=project_id,
        integration_type="github",
        name="github",
        webhook_token=uuid.uuid4().hex,
        enabled=True,
    )
    db.add(integ)
    await db.flush()
    return integ


async def _add_event(
    db, integration_id, event_type, *, when, payload=None, external_id=None
) -> IntegrationEvent:
    event = IntegrationEvent(
        integration_id=integration_id,
        event_type=event_type,
        payload=payload,
        external_id=external_id,
        created_at=when,
    )
    db.add(event)
    await db.flush()
    return event


class StubAIService:
    """Minimal stand-in for AIService used by prediction/anomaly modules."""

    def __init__(self, result=None, exc: Exception | None = None):
        self.result = result
        self.exc = exc
        self.calls: list[list[dict]] = []

    async def chat(self, messages):
        self.calls.append(messages)
        if self.exc is not None:
            raise self.exc
        return self.result


# --------------------------------------------------------------------------
# DORA calculator
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dora_lead_time_for_changes(db_session, seed_project):
    item = await _add_work_item(
        db_session, seed_project.id, created_at=_days_ago(2)
    )
    release = await _add_release(
        db_session,
        seed_project.id,
        status=ReleaseStatus.released.value,
        released_at=_days_ago(1),
    )
    db_session.add(
        ReleaseItem(
            release_id=release.id, work_item_id=item.id, title="linked item"
        )
    )
    await db_session.flush()

    calc = DORACalculator(db_session)
    result = await calc._lead_time_for_changes(seed_project.id, days=90)
    assert result["median_hours"] == pytest.approx(24.0, abs=0.1)
    assert result["median_days"] == pytest.approx(1.0, abs=0.01)
    assert result["summary"]["count"] == 1


@pytest.mark.asyncio
async def test_dora_lead_time_for_changes_empty(db_session):
    calc = DORACalculator(db_session)
    result = await calc._lead_time_for_changes(uuid.uuid4(), days=90)
    assert result["median_hours"] is None
    assert result["median_days"] is None
    assert result["summary"]["count"] == 0


@pytest.mark.asyncio
async def test_dora_change_failure_rate(db_session, seed_project, seed_user):
    # Release with a bug reported shortly after -> failed.
    await _add_release(
        db_session,
        seed_project.id,
        status=ReleaseStatus.released.value,
        released_at=_days_ago(5),
    )
    # Release with no follow-up issues -> not failed.
    await _add_release(
        db_session,
        seed_project.id,
        status=ReleaseStatus.released.value,
        released_at=_days_ago(10),
    )
    await _add_issue(
        db_session,
        seed_project.id,
        seed_user.id,
        created_at=_days_ago(2),
    )
    # Defect type outside bug must not count.
    await _add_issue(
        db_session,
        seed_project.id,
        seed_user.id,
        type="task",
        created_at=_days_ago(4),
    )

    calc = DORACalculator(db_session)
    result = await calc._change_failure_rate(seed_project.id, days=90)
    assert result["total_releases"] == 2
    assert result["failed_count"] == 1
    assert result["rate_pct"] == 50.0


@pytest.mark.asyncio
async def test_dora_change_failure_rate_no_releases(db_session):
    calc = DORACalculator(db_session)
    result = await calc._change_failure_rate(uuid.uuid4(), days=90)
    assert result == {"rate_pct": 0, "failed_count": 0, "total_releases": 0}


@pytest.mark.asyncio
async def test_dora_time_to_restore(db_session, seed_project, seed_user):
    # Resolved critical issue: 24h to restore (resolved -> done, JR-M05).
    await _add_issue(
        db_session,
        seed_project.id,
        seed_user.id,
        severity="critical",
        status="done",
        created_at=_days_ago(2),
        updated_at=_days_ago(1),
    )
    # Closed high issue: 48h.
    await _add_issue(
        db_session,
        seed_project.id,
        seed_user.id,
        severity="high",
        status="closed",
        created_at=_days_ago(4),
        updated_at=_days_ago(2),
    )
    # Excluded: still open (needs_triage).
    await _add_issue(
        db_session,
        seed_project.id,
        seed_user.id,
        severity="critical",
        status="needs_triage",
        created_at=_days_ago(2),
    )
    # Excluded: low severity.
    await _add_issue(
        db_session,
        seed_project.id,
        seed_user.id,
        severity="minor",
        status="done",
        created_at=_days_ago(2),
        updated_at=_days_ago(1),
    )

    calc = DORACalculator(db_session)
    result = await calc._time_to_restore(seed_project.id, days=90)
    assert result["summary"]["count"] == 2
    assert result["median_hours"] == pytest.approx(36.0, abs=0.1)
    assert result["median_days"] == pytest.approx(1.5, abs=0.01)


@pytest.mark.asyncio
async def test_dora_time_to_restore_empty(db_session):
    calc = DORACalculator(db_session)
    result = await calc._time_to_restore(uuid.uuid4(), days=90)
    assert result["median_hours"] is None
    assert result["median_days"] is None


def test_dora_classify_high():
    level = DORACalculator._classify(
        {"per_day": 0.2, "per_week": 1.4, "count": 6},
        {"median_days": 5.0},
        {"rate_pct": 10.0},
        {"median_hours": 12.0},
    )
    assert level == "high"


def test_dora_classify_medium():
    level = DORACalculator._classify(
        {"per_day": 0.0, "per_week": 2.0, "count": 4},
        {"median_days": 20.0},
        {"rate_pct": 20.0},
        {"median_hours": 100.0},
    )
    assert level == "medium"


# --------------------------------------------------------------------------
# Git metrics calculator
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_git_metrics_full_flow(db_session, seed_project):
    integ = await _add_git_integration(db_session, seed_project.id)
    base = _days_ago(5)
    pr = IntegrationEventType.pull_request.value
    merge = IntegrationEventType.pull_request_merge.value
    push = IntegrationEventType.push.value

    # PR 101: opened then merged 4h later.
    await _add_event(
        db_session,
        integ.id,
        pr,
        when=base,
        payload=json.dumps({"action": "opened", "pr_number": 101}),
    )
    await _add_event(
        db_session,
        integ.id,
        merge,
        when=base + timedelta(hours=4),
        payload=json.dumps({"pr_number": 101}),
    )
    # PR 102: identified via external_id, merged after 1h; merge payload is
    # invalid JSON so the external_id fallback is used as well.
    await _add_event(
        db_session,
        integ.id,
        pr,
        when=base + timedelta(hours=1),
        payload=json.dumps({"action": "opened"}),
        external_id="102",
    )
    await _add_event(
        db_session,
        integ.id,
        merge,
        when=base + timedelta(hours=2),
        payload="{not-json",
        external_id="102",
    )
    # PR 103: opened but never merged -> stays open.
    await _add_event(
        db_session,
        integ.id,
        pr,
        when=base,
        payload=json.dumps({"action": "opened", "pr_number": 103}),
    )
    # Broken payload: skipped without raising.
    await _add_event(
        db_session, integ.id, pr, when=base, payload="{broken"
    )
    # Merge for a PR never seen as opened: ignored.
    await _add_event(
        db_session,
        integ.id,
        merge,
        when=base + timedelta(hours=5),
        payload=json.dumps({"pr_number": 999}),
    )
    # Non-open action: ignored.
    await _add_event(
        db_session,
        integ.id,
        pr,
        when=base,
        payload=json.dumps({"action": "closed", "pr_number": 104}),
    )

    # Push events for commit metrics.
    await _add_event(
        db_session,
        integ.id,
        push,
        when=base,
        payload=json.dumps(
            {"commits": [{"author": {"name": "alice"}}, {"author": "bob"}]}
        ),
    )
    await _add_event(
        db_session,
        integ.id,
        push,
        when=base + timedelta(days=1),
        payload=json.dumps({"commits": [{"author": ""}, {"author": {}}]}),
    )
    # Broken push payload: counted as zero commits.
    await _add_event(
        db_session, integ.id, push, when=base, payload="{broken"
    )
    # Non-list commits value: skipped.
    await _add_event(
        db_session,
        integ.id,
        push,
        when=base,
        payload=json.dumps({"commits": "not-a-list"}),
    )

    calc = GitMetricsCalculator(db_session)
    result = await calc.calculate(seed_project.id, days=30)

    review = result["code_review"]
    assert review["review_count"] == 2
    assert review["avg_review_hours"] == pytest.approx(2.5, abs=0.01)
    assert review["median_review_hours"] == pytest.approx(2.5, abs=0.01)
    assert review["open_prs"] == 1
    assert review["summary"]["count"] == 2

    commits = result["commits"]
    assert commits["total_commits"] == 4
    assert commits["unique_contributors"] == 3
    assert commits["by_author"] == {"unknown": 2, "alice": 1, "bob": 1}
    assert len(commits["daily"]) == 2
    assert commits["avg_daily_commits"] == pytest.approx(4 / 30, abs=0.05)

    prs = result["pull_requests"]
    assert prs["opened"] == 5
    assert prs["merged"] == 3
    assert prs["merge_rate_pct"] == 60.0


@pytest.mark.asyncio
async def test_git_metrics_integration_without_events(db_session, seed_project):
    await _add_git_integration(db_session, seed_project.id)

    calc = GitMetricsCalculator(db_session)
    review = await calc._code_review_metrics(seed_project.id, days=30)
    assert review["review_count"] == 0
    assert review["avg_review_hours"] is None
    assert review["open_prs"] == 0

    commits = await calc._commit_metrics(seed_project.id, days=30)
    assert commits["total_commits"] == 0
    assert commits["daily"] == []
    assert commits["by_author"] == {}
    assert commits["unique_contributors"] == 0

    prs = await calc._pr_throughput(seed_project.id, days=30)
    assert prs == {"opened": 0, "merged": 0, "merge_rate_pct": 0}


# --------------------------------------------------------------------------
# Lead time calculator
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_lead_time_for_done_work_item(db_session, seed_project):
    item = await _add_work_item(
        db_session,
        seed_project.id,
        status="done",
        created_at=_hours_ago(48),
        updated_at=_now(),
    )
    calc = LeadTimeCalculator(db_session)
    hours = await calc.calculate_for_work_item(item.id)
    assert hours == pytest.approx(48.0, abs=0.1)


@pytest.mark.asyncio
async def test_lead_time_not_done_or_missing(db_session, seed_project):
    item = await _add_work_item(
        db_session, seed_project.id, status="in_progress"
    )
    calc = LeadTimeCalculator(db_session)
    assert await calc.calculate_for_work_item(item.id) is None
    assert await calc.calculate_for_work_item(uuid.uuid4()) is None


@pytest.mark.asyncio
async def test_lead_time_missing_timestamps(db_session, monkeypatch):
    """A done item without updated_at yields None (defensive branch)."""
    calc = LeadTimeCalculator(db_session)
    item = SimpleNamespace(
        status="done", created_at=_now(), updated_at=None
    )

    class _FakeResult:
        def scalar_one_or_none(self):
            return item

    async def fake_execute(_stmt):
        return _FakeResult()

    monkeypatch.setattr(db_session, "execute", fake_execute)
    assert await calc.calculate_for_work_item(uuid.uuid4()) is None


@pytest.mark.asyncio
async def test_lead_time_for_project(db_session, seed_project):
    await _add_work_item(
        db_session,
        seed_project.id,
        type="task",
        status="done",
        created_at=_days_ago(3),
        updated_at=_days_ago(1),
    )
    await _add_work_item(
        db_session,
        seed_project.id,
        type="task",
        status="done",
        created_at=_days_ago(2),
        updated_at=_days_ago(1),
    )
    await _add_work_item(
        db_session,
        seed_project.id,
        type="bug",
        status="closed",
        created_at=_days_ago(5),
        updated_at=_days_ago(2),
    )
    # Outside the 30-day window: excluded.
    await _add_work_item(
        db_session,
        seed_project.id,
        type="task",
        status="done",
        created_at=_days_ago(80),
        updated_at=_days_ago(60),
    )

    calc = LeadTimeCalculator(db_session)
    result = await calc.calculate_for_project(seed_project.id, days=30)

    assert result["project_id"] == str(seed_project.id)
    assert result["summary"]["count"] == 3
    assert result["summary"]["p50"] == pytest.approx(48.0, abs=0.1)
    assert set(result["breakdown_by_type"]) == {"task", "bug"}
    assert result["breakdown_by_type"]["task"]["count"] == 2
    assert result["breakdown_by_type"]["bug"]["count"] == 1
    # Two distinct completion days, sorted ascending.
    assert len(result["daily"]) == 2
    assert result["daily"][0]["date"] <= result["daily"][1]["date"]


# --------------------------------------------------------------------------
# Prediction engine
# --------------------------------------------------------------------------


async def _add_sprint(db, project_id, status, *, end_date, name="Sprint"):
    sprint = Sprint(
        project_id=project_id,
        name=name,
        status=status,
        start_date=_now().date() - timedelta(days=14),
        end_date=end_date,
    )
    db.add(sprint)
    await db.flush()
    return sprint


async def _add_sprint_items(db, project_id, sprint_id, done: int, todo: int):
    # JR-M09: sprint items are membership rows; done/todo semantics live on work items.
    for i in range(done):
        wi = WorkItem(
            title=f"done-{i}",
            project_id=project_id,
            reporter_id=None,
            type="task",
            status="done",
        )
        db.add(wi)
        await db.flush()
        db.add(SprintItem(sprint_id=sprint_id, work_item_id=wi.id))
    for i in range(todo):
        wi = WorkItem(
            title=f"todo-{i}",
            project_id=project_id,
            reporter_id=None,
            type="task",
            status="needs_triage",
        )
        db.add(wi)
        await db.flush()
        db.add(SprintItem(sprint_id=sprint_id, work_item_id=wi.id))
    await db.flush()


@pytest.mark.asyncio
async def test_predict_sprint_with_historical_velocity(db_session, seed_project):
    # Two completed past sprints: velocities 3 and 1 -> avg 2.0.
    past1 = await _add_sprint(
        db_session,
        seed_project.id,
        SprintStatus.completed.value,
        end_date=_now().date() - timedelta(days=10),
        name="Past 1",
    )
    await _add_sprint_items(db_session, seed_project.id, past1.id, done=3, todo=1)
    past2 = await _add_sprint(
        db_session,
        seed_project.id,
        SprintStatus.completed.value,
        end_date=_now().date() - timedelta(days=20),
        name="Past 2",
    )
    await _add_sprint_items(db_session, seed_project.id, past2.id, done=1, todo=0)

    current = await _add_sprint(
        db_session,
        seed_project.id,
        SprintStatus.active.value,
        end_date=_now().date() + timedelta(days=7),
        name="Current",
    )
    await _add_sprint_items(db_session, seed_project.id, current.id, done=1, todo=3)

    engine = PredictionEngine(db_session)
    result = await engine.predict_sprint_completion(current.id)

    assert result["historical_velocity"] == 2.0
    assert result["remaining_items"] == 3
    assert result["days_remaining"] == 7
    # required rate 3/7 vs historical 2/14 -> probability ~0.33.
    assert result["completion_probability"] == pytest.approx(1 / 3, abs=0.01)
    assert result["estimated_completion_date"] is not None
    assert any("50%" in risk for risk in result["risk_factors"])
    assert result["ai_recommendations"] is None


@pytest.mark.asyncio
async def test_predict_sprint_without_end_date_all_done(db_session, seed_project):
    sprint = Sprint(
        project_id=seed_project.id,
        name="No end",
        status=SprintStatus.active.value,
        start_date=None,
        end_date=None,
    )
    db_session.add(sprint)
    await db_session.flush()
    await _add_sprint_items(db_session, seed_project.id, sprint.id, done=2, todo=0)

    engine = PredictionEngine(db_session)
    result = await engine.predict_sprint_completion(sprint.id)
    assert result["days_remaining"] == 0
    assert result["completion_probability"] == 1.0
    assert result["estimated_completion_date"] is None


async def _sprint_with_remaining(db_session, project_id):
    sprint = await _add_sprint(
        db_session,
        project_id,
        SprintStatus.active.value,
        end_date=_now().date() + timedelta(days=1),
        name="AI sprint",
    )
    await _add_sprint_items(db_session, project_id, sprint.id, done=0, todo=4)
    return sprint


@pytest.mark.asyncio
async def test_predict_sprint_ai_string_recommendations(db_session, seed_project):
    sprint = await _sprint_with_remaining(db_session, seed_project.id)
    ai = StubAIService(result="建议一；建议二")
    engine = PredictionEngine(db_session, ai_service=ai)
    result = await engine.predict_sprint_completion(sprint.id)
    assert result["ai_recommendations"] == "建议一；建议二"
    assert len(ai.calls) == 1


@pytest.mark.asyncio
async def test_predict_sprint_ai_non_string_result(db_session, seed_project):
    sprint = await _sprint_with_remaining(db_session, seed_project.id)
    ai = StubAIService(result={"tips": ["a"]})
    engine = PredictionEngine(db_session, ai_service=ai)
    result = await engine.predict_sprint_completion(sprint.id)
    assert result["ai_recommendations"] == json.dumps({"tips": ["a"]})


@pytest.mark.asyncio
async def test_predict_sprint_ai_failure_is_swallowed(db_session, seed_project):
    sprint = await _sprint_with_remaining(db_session, seed_project.id)
    ai = StubAIService(exc=RuntimeError("provider down"))
    engine = PredictionEngine(db_session, ai_service=ai)
    result = await engine.predict_sprint_completion(sprint.id)
    assert result["ai_recommendations"] is None


async def _seed_delivery_project(db_session, project_id):
    """One done item (with audit-log cycle time) and two remaining items."""
    done_item = await _add_work_item(
        db_session,
        project_id,
        status="done",
        created_at=_days_ago(3),
        updated_at=_days_ago(1),
    )
    db_session.add(
        AuditLog(
            entity_id=str(done_item.id),
            entity_type="work_item",
            action="status_changed",
            changes='{"old": "todo", "new": "in_progress"}',
            created_at=_days_ago(2),
        )
    )
    db_session.add(
        AuditLog(
            entity_id=str(done_item.id),
            entity_type="work_item",
            action="status_changed",
            changes='{"old": "in_progress", "new": "done"}',
            created_at=_days_ago(1),
        )
    )
    await _add_work_item(db_session, project_id, status="in_progress")
    await _add_work_item(db_session, project_id, status="needs_triage")
    await db_session.flush()


@pytest.mark.asyncio
async def test_predict_project_delivery_with_ai(db_session, seed_project):
    await _seed_delivery_project(db_session, seed_project.id)
    ai = StubAIService(result="风险分析完成")
    engine = PredictionEngine(db_session, ai_service=ai)

    result = await engine.predict_project_delivery(seed_project.id)
    assert result["remaining_items"] == 2
    assert result["weekly_throughput"] == pytest.approx(1 / 4.3, abs=0.05)
    assert result["avg_cycle_time_hours"] == pytest.approx(24.0, abs=0.2)
    assert result["estimated_completion_date"] is not None
    assert result["ai_analysis"] == "风险分析完成"
    assert len(ai.calls) == 1


@pytest.mark.asyncio
async def test_predict_project_delivery_ai_non_string(db_session, seed_project):
    await _seed_delivery_project(db_session, seed_project.id)
    ai = StubAIService(result={"risk": "low"})
    engine = PredictionEngine(db_session, ai_service=ai)

    result = await engine.predict_project_delivery(seed_project.id)
    assert result["ai_analysis"] == json.dumps({"risk": "low"})


@pytest.mark.asyncio
async def test_predict_project_delivery_ai_failure_is_swallowed(
    db_session, seed_project
):
    await _seed_delivery_project(db_session, seed_project.id)
    ai = StubAIService(exc=RuntimeError("boom"))
    engine = PredictionEngine(db_session, ai_service=ai)

    result = await engine.predict_project_delivery(seed_project.id)
    assert result["ai_analysis"] is None


@pytest.mark.asyncio
async def test_predict_project_delivery_no_remaining_skips_ai(
    db_session, seed_project
):
    # One done item with cycle history but nothing remaining.
    done_item = await _add_work_item(
        db_session,
        seed_project.id,
        status="done",
        created_at=_days_ago(2),
        updated_at=_days_ago(1),
    )
    db_session.add(
        AuditLog(
            entity_id=str(done_item.id),
            entity_type="work_item",
            action="status_changed",
            changes='{"old": "in_progress", "new": "done"}',
            created_at=_days_ago(1),
        )
    )
    db_session.add(
        AuditLog(
            entity_id=str(done_item.id),
            entity_type="work_item",
            action="status_changed",
            changes='{"old": "todo", "new": "in_progress"}',
            created_at=_days_ago(2),
        )
    )
    await db_session.flush()

    ai = StubAIService(result="should not be called")
    engine = PredictionEngine(db_session, ai_service=ai)
    result = await engine.predict_project_delivery(seed_project.id)
    assert result["remaining_items"] == 0
    assert result["ai_analysis"] is None
    assert ai.calls == []
    assert result["estimated_completion_date"] is not None


@pytest.mark.asyncio
async def test_predict_project_delivery_zero_throughput_raises(
    db_session, seed_project
):
    """With zero throughput the estimate falls back to None; the current code
    then fails on round(None) when formatting cycle time — pin that behavior."""
    await _add_work_item(db_session, seed_project.id, status="in_progress")

    engine = PredictionEngine(db_session)
    with pytest.raises(TypeError):
        await engine.predict_project_delivery(seed_project.id)


# --------------------------------------------------------------------------
# Alert engine
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_alerts_throughput_bottleneck_and_wip(
    db_session, seed_project, seed_user
):
    db_session.add(
        ProjectMember(
            project_id=seed_project.id, user_id=seed_user.id, role="admin"
        )
    )

    # Throughput drop: 1 done item in the current 14d window vs 10 in the
    # previous window -> -90% trend.
    await _add_work_item(
        db_session,
        seed_project.id,
        status="done",
        updated_at=_days_ago(1),
    )
    for _ in range(10):
        await _add_work_item(
            db_session,
            seed_project.id,
            status="done",
            updated_at=_days_ago(20),
        )

    # Bottleneck: 6 in-progress items stuck for 10 days (threshold is > 5).
    for _ in range(6):
        await _add_work_item(
            db_session,
            seed_project.id,
            status="in_progress",
            updated_at=_days_ago(10),
        )

    # WIP overlimit: bring in_progress to 11 (limit 10) and add 9 items in
    # needs_validation (limit 8) -> two statuses over limit.
    for _ in range(5):
        await _add_work_item(db_session, seed_project.id, status="in_progress")
    for _ in range(9):
        await _add_work_item(
            db_session, seed_project.id, status="needs_validation"
        )
    await db_session.flush()

    engine = AlertEngine(db_session)
    triggered = await engine.check_and_notify(seed_project.id)

    types = {alert["type"] for alert in triggered}
    assert types == {"throughput_drop", "bottleneck_buildup", "wip_overlimit"}

    notifs = (
        (await db_session.execute(select(Notification))).scalars().all()
    )
    # One notification per member per triggered alert.
    assert len(notifs) == 3
    assert all(n.recipient_id == seed_user.id for n in notifs)
    assert all(n.project_id == seed_project.id for n in notifs)


@pytest.mark.asyncio
async def test_alerts_nothing_triggered_on_empty_project(
    db_session, seed_project
):
    engine = AlertEngine(db_session)
    triggered = await engine.check_and_notify(seed_project.id)
    assert triggered == []


# --------------------------------------------------------------------------
# Anomaly detection
# --------------------------------------------------------------------------


def _patch_anomaly_calculators(
    monkeypatch,
    *,
    ct_daily=None,
    tp=None,
    wip_statuses=None,
    stuck=None,
    quality=None,
):
    ct_calc = MagicMock()
    ct_calc.calculate_for_project = AsyncMock(
        return_value={"daily": ct_daily or []}
    )
    tp_calc = MagicMock()
    tp_calc.calculate_for_project = AsyncMock(
        return_value=tp
        or {"trend_pct": 0, "current_count": 0, "previous_count": 0}
    )
    wip_calc = MagicMock()
    wip_calc.get_wip_status = AsyncMock(
        return_value={"statuses": wip_statuses or {}}
    )
    wip_calc.detect_bottlenecks = AsyncMock(
        return_value=stuck or {"total_stuck": 0, "bottlenecks": []}
    )
    qt_calc = MagicMock()
    qt_calc.calculate = AsyncMock(
        return_value=quality
        or {
            "defect_density": {
                "trend_pct": 0,
                "current_count": 0,
                "previous_count": 0,
            }
        }
    )
    monkeypatch.setattr(
        anomaly_mod, "CycleTimeCalculator", MagicMock(return_value=ct_calc)
    )
    monkeypatch.setattr(
        anomaly_mod, "ThroughputCalculator", MagicMock(return_value=tp_calc)
    )
    monkeypatch.setattr(
        anomaly_mod, "WIPCalculator", MagicMock(return_value=wip_calc)
    )
    monkeypatch.setattr(
        anomaly_mod,
        "QualityTrendsCalculator",
        MagicMock(return_value=qt_calc),
    )


@pytest.mark.asyncio
async def test_anomaly_wip_bottleneck_defect_and_ai_json_string(monkeypatch):
    _patch_anomaly_calculators(
        monkeypatch,
        wip_statuses={
            "in_progress": {"count": 12, "wip_limit": 10, "over_limit": True}
        },
        stuck={
            "total_stuck": 6,
            "bottlenecks": [{"status": "in_progress", "count": 6}],
        },
        quality={
            "defect_density": {
                "trend_pct": 80.0,
                "current_count": 9,
                "previous_count": 5,
            }
        },
    )
    ai = StubAIService(
        result='{"root_causes": ["c1"], "recommendations": ["r1"],'
        ' "priority_actions": ["a1"]}'
    )
    detector = AnomalyDetector(MagicMock(), ai_service=ai)

    result = await detector.detect(uuid.uuid4())
    types = {a["type"] for a in result["anomalies"]}
    assert types == {"wip_overload", "bottleneck_buildup", "defect_spike"}
    assert result["anomaly_count"] == 3
    # JSON string responses are parsed into a dict.
    assert result["ai_analysis"] == {
        "root_causes": ["c1"],
        "recommendations": ["r1"],
        "priority_actions": ["a1"],
    }


@pytest.mark.asyncio
async def test_anomaly_ai_dict_passthrough_and_failure(monkeypatch):
    _patch_anomaly_calculators(
        monkeypatch,
        tp={"trend_pct": -60, "current_count": 2, "previous_count": 5},
    )

    detector = AnomalyDetector(
        MagicMock(), ai_service=StubAIService(result={"root_causes": []})
    )
    result = await detector.detect(uuid.uuid4())
    assert result["ai_analysis"] == {"root_causes": []}

    failing = AnomalyDetector(
        MagicMock(), ai_service=StubAIService(exc=RuntimeError("no ai"))
    )
    result = await failing.detect(uuid.uuid4())
    assert result["anomaly_count"] == 1
    assert result["ai_analysis"] is None


@pytest.mark.asyncio
async def test_anomaly_ai_analyze_without_service():
    detector = AnomalyDetector(MagicMock(), ai_service=None)
    analysis = await detector._ai_analyze(uuid.uuid4(), [{"type": "x"}])
    assert analysis is None


# --------------------------------------------------------------------------
# Metrics cache
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_sweep_evicts_expired_entries(monkeypatch):
    MetricsCache.invalidate()
    fixed_now = 64 * 1000.0  # divisible by 64 so the periodic sweep runs
    monkeypatch.setattr(cache_mod.time, "time", lambda: fixed_now)
    try:
        cache_mod._CACHE["stale"] = (
            fixed_now - cache_mod._MAX_TTL - 10,
            "old-value",
        )
        cache_mod._CACHE["keeper"] = (fixed_now - 100, "keep-value")

        calls: list[int] = []

        async def compute():
            calls.append(1)
            return "fresh-value"

        result = await MetricsCache(ttl_seconds=300).get_or_compute(
            "fresh", compute
        )
        assert result == "fresh-value"
        assert calls == [1]
        # Expired entry was swept; fresh-ish entry survived.
        assert "stale" not in cache_mod._CACHE
        assert "keeper" in cache_mod._CACHE
    finally:
        MetricsCache.invalidate()


@pytest.mark.asyncio
async def test_cache_max_entries_evicts_oldest(monkeypatch):
    MetricsCache.invalidate()
    monkeypatch.setattr(cache_mod, "MAX_ENTRIES", 2)
    try:
        cache = MetricsCache(ttl_seconds=300)

        def make_value(value):
            async def compute():
                return value

            return compute

        await cache.get_or_compute("a", make_value(1))
        await cache.get_or_compute("b", make_value(2))
        await cache.get_or_compute("c", make_value(3))

        # Oldest entry ("a") evicted to honor the cap.
        assert "a" not in cache_mod._CACHE
        assert cache_mod._CACHE["b"][1] == 2
        assert cache_mod._CACHE["c"][1] == 3

        stats = MetricsCache.stats()
        assert stats == {"entries": 2, "max_entries": 2}
    finally:
        MetricsCache.invalidate()


@pytest.mark.asyncio
async def test_cache_stats_and_invalidate_pattern():
    MetricsCache.invalidate()
    try:
        async def compute():
            return 1

        cache = MetricsCache(ttl_seconds=300)
        await cache.get_or_compute("metrics:p1:x", compute)
        await cache.get_or_compute("metrics:p2:y", compute)

        stats = MetricsCache.stats()
        assert stats["entries"] == 2
        assert stats["max_entries"] == cache_mod.MAX_ENTRIES

        assert MetricsCache.invalidate("metrics:p1") == 1
        assert MetricsCache.invalidate() == 1
        assert MetricsCache.stats()["entries"] == 0
    finally:
        MetricsCache.invalidate()
