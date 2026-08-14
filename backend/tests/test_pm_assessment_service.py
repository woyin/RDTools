"""Service-level tests for the PM assessment auto-scoring calculators."""

import uuid
from datetime import date, datetime

import pytest
from sqlalchemy import select

from app.models.automation import AutomationRule
from app.models.issue import Issue, IssueStatus
from app.models.pm_assessment import (
    AssessmentDimension,
    AssessmentRecord,
    AssessmentStatus,
    AssessmentTemplate,
    DimensionScore,
)
from app.models.risk_alert import RiskAlert, RiskAlertStatus
from app.models.sprint import Sprint, SprintItem, SprintItemStatus, SprintStatus
from app.models.test_run import (
    TestRun as RunModel,
    TestRunResult as RunResultModel,
)
from app.models.test_run import TestRunResultStatus as ResultStatus
from app.models.wiki import WikiPage, WikiSpace
from app.models.work_item import WorkItem, WorkItemStatus
from app.pm_assessment.service import PMAssessmentService, _score_to_level


def test_score_to_level_thresholds():
    assert _score_to_level(95) == "卓越 (S)"
    assert _score_to_level(90) == "卓越 (S)"
    assert _score_to_level(85) == "优秀 (A)"
    assert _score_to_level(75) == "良好 (B)"
    assert _score_to_level(65) == "合格 (C)"
    assert _score_to_level(59.9) == "待改进 (D)"
    assert _score_to_level(0) == "待改进 (D)"


async def _record_with_rules(db_session, seed_user, seed_project, rules, weight=1.0):
    template = AssessmentTemplate(name=f"t-{uuid.uuid4().hex[:6]}")
    db_session.add(template)
    await db_session.flush()
    for rule in rules:
        db_session.add(
            AssessmentDimension(
                template_id=template.id,
                name=f"dim-{rule}",
                category="delivery",
                weight=weight,
                auto_score_rule=rule,
            )
        )
    await db_session.flush()
    record = AssessmentRecord(
        template_id=template.id,
        project_id=seed_project.id,
        pm_user_id=seed_user.id,
        status=AssessmentStatus.draft.value,
    )
    db_session.add(record)
    await db_session.flush()
    dims = (
        await db_session.execute(
            select(AssessmentDimension).where(
                AssessmentDimension.template_id == template.id
            )
        )
    ).scalars().all()
    for dim in dims:
        db_session.add(
            DimensionScore(record_id=record.id, dimension_id=dim.id, score=0.0)
        )
    await db_session.flush()
    await db_session.refresh(record)
    return record


# ---------------------------------------------------------------------------
# on_time_delivery
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_on_time_delivery_no_sprints_defaults_to_70(db_session, seed_project):
    score, evidence = await PMAssessmentService(db_session)._calc_on_time_delivery(
        seed_project.id, 30
    )
    assert score == 70.0
    assert "默认" in evidence


@pytest.mark.asyncio
async def test_on_time_delivery_all_dated_sprints(db_session, seed_project):
    db_session.add_all(
        [
            Sprint(
                project_id=seed_project.id,
                name="S1",
                status=SprintStatus.completed.value,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 1, 14),
            ),
            Sprint(
                project_id=seed_project.id,
                name="S2",
                status=SprintStatus.completed.value,
            ),
        ]
    )
    await db_session.flush()
    score, evidence = await PMAssessmentService(db_session)._calc_on_time_delivery(
        seed_project.id, 30
    )
    assert score == pytest.approx(40 + 50 * 0.6)
    assert "50%" in evidence


# ---------------------------------------------------------------------------
# velocity_trend
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_velocity_trend_insufficient_data(db_session, seed_project):
    db_session.add(
        Sprint(
            project_id=seed_project.id,
            name="only",
            status=SprintStatus.completed.value,
        )
    )
    await db_session.flush()
    score, evidence = await PMAssessmentService(db_session)._calc_velocity_trend(
        seed_project.id, 30
    )
    assert score == 70.0
    assert "不足" in evidence


@pytest.mark.asyncio
async def test_velocity_trend_no_done_items(db_session, seed_project):
    sprints = [
        Sprint(project_id=seed_project.id, name=f"S{i}", status=SprintStatus.completed.value)
        for i in range(2)
    ]
    db_session.add_all(sprints)
    await db_session.flush()
    score, _ = await PMAssessmentService(db_session)._calc_velocity_trend(
        seed_project.id, 30
    )
    assert score == 70.0


@pytest.mark.asyncio
async def test_velocity_trend_improving_scores_high(db_session, seed_project):
    older = Sprint(
        project_id=seed_project.id, name="older", status=SprintStatus.completed.value,
        created_at=datetime(2026, 1, 1, 12, 0, 0)
    )
    newer = Sprint(
        project_id=seed_project.id, name="newer", status=SprintStatus.completed.value,
        created_at=datetime(2026, 1, 10, 12, 0, 0)
    )
    db_session.add_all([older, newer])
    await db_session.flush()
    db_session.add_all(
        [
            SprintItem(
                sprint_id=newer.id, title="big", status=SprintItemStatus.done.value,
                story_points=20,
            ),
            SprintItem(
                sprint_id=older.id, title="small", status=SprintItemStatus.done.value,
                story_points=5,
            ),
        ]
    )
    await db_session.flush()
    score, evidence = await PMAssessmentService(db_session)._calc_velocity_trend(
        seed_project.id, 30
    )
    assert score >= 80
    assert "趋势比" in evidence


@pytest.mark.asyncio
async def test_velocity_trend_declining_scores_low(db_session, seed_project):
    older = Sprint(
        project_id=seed_project.id, name="older", status=SprintStatus.completed.value,
        created_at=datetime(2026, 1, 1, 12, 0, 0)
    )
    newer = Sprint(
        project_id=seed_project.id, name="newer", status=SprintStatus.completed.value,
        created_at=datetime(2026, 1, 10, 12, 0, 0)
    )
    db_session.add_all([older, newer])
    await db_session.flush()
    db_session.add_all(
        [
            SprintItem(
                sprint_id=newer.id, title="small", status=SprintItemStatus.done.value,
                story_points=2,
            ),
            SprintItem(
                sprint_id=older.id, title="big", status=SprintItemStatus.done.value,
                story_points=20,
            ),
        ]
    )
    await db_session.flush()
    score, _ = await PMAssessmentService(db_session)._calc_velocity_trend(
        seed_project.id, 30
    )
    # trend_ratio = 0.3 -> max(40, 24) = 40
    assert score == 40.0


@pytest.mark.asyncio
async def test_velocity_trend_stable_middle_band(db_session, seed_project):
    older = Sprint(
        project_id=seed_project.id, name="older", status=SprintStatus.completed.value,
        created_at=datetime(2026, 1, 1, 12, 0, 0)
    )
    newer = Sprint(
        project_id=seed_project.id, name="newer", status=SprintStatus.completed.value,
        created_at=datetime(2026, 1, 10, 12, 0, 0)
    )
    db_session.add_all([older, newer])
    await db_session.flush()
    db_session.add_all(
        [
            SprintItem(
                sprint_id=newer.id, title="a", status=SprintItemStatus.done.value,
                story_points=9,
            ),
            SprintItem(
                sprint_id=older.id, title="b", status=SprintItemStatus.done.value,
                story_points=11,
            ),
        ]
    )
    await db_session.flush()
    score, _ = await PMAssessmentService(db_session)._calc_velocity_trend(
        seed_project.id, 30
    )
    # trend_ratio = 0.9 -> 60 + 0.3 * 100 = 90
    assert score == pytest.approx(90.0)


# ---------------------------------------------------------------------------
# defect_density
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_defect_density_no_work_items(db_session, seed_project):
    score, evidence = await PMAssessmentService(db_session)._calc_defect_density(
        seed_project.id, 30
    )
    assert score == 70.0
    assert "默认" in evidence


@pytest.mark.asyncio
async def test_defect_density_zero_bugs(db_session, seed_user, seed_project):
    db_session.add(
        WorkItem(
            title="wi", project_id=seed_project.id, reporter_id=seed_user.id,
            status=WorkItemStatus.in_progress.value,
        )
    )
    await db_session.flush()
    score, _ = await PMAssessmentService(db_session)._calc_defect_density(
        seed_project.id, 30
    )
    assert score == 100.0


@pytest.mark.asyncio
async def test_defect_density_buckets(db_session, seed_user, seed_project):
    db_session.add_all(
        [
            WorkItem(
                title=f"wi-{i}", project_id=seed_project.id,
                reporter_id=seed_user.id, status=WorkItemStatus.in_progress.value,
            )
            for i in range(10)
        ]
    )
    await db_session.flush()

    service = PMAssessmentService(db_session)
    for bug_index, expected in ((0, 80.0), (1, 65.0), (2, 40.0)):
        db_session.add(
            Issue(
                project_id=seed_project.id,
                issue_key=f"BUG-{uuid.uuid4().hex[:8].upper()}",
                summary=f"bug {bug_index}",
                status=IssueStatus.open.value,
                reporter_id=seed_user.id,
            )
        )
        await db_session.flush()
        score, _ = await service._calc_defect_density(seed_project.id, 30)
        assert score == pytest.approx(expected)


# ---------------------------------------------------------------------------
# test_pass_rate
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_test_pass_rate_no_runs(db_session, seed_project):
    score, evidence = await PMAssessmentService(db_session)._calc_test_pass_rate(
        seed_project.id, 30
    )
    assert score == 70.0
    assert "默认" in evidence


@pytest.mark.asyncio
async def test_test_pass_rate_mixed_results(db_session, seed_project):
    run = RunModel(project_id=seed_project.id, name="run")
    db_session.add(run)
    await db_session.flush()
    db_session.add_all(
        [
            RunResultModel(run_id=run.id, status=ResultStatus.passed.value),
            RunResultModel(run_id=run.id, status=ResultStatus.passed.value),
            RunResultModel(run_id=run.id, status=ResultStatus.failed.value),
            RunResultModel(run_id=run.id, status=ResultStatus.skipped.value),
        ]
    )
    await db_session.flush()
    score, evidence = await PMAssessmentService(db_session)._calc_test_pass_rate(
        seed_project.id, 30
    )
    assert score == 50.0
    assert "2/4" in evidence


# ---------------------------------------------------------------------------
# code_review_quality / team_collaboration fallbacks
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_code_review_quality_zero_coverage_without_git_data(db_session, seed_project):
    score, evidence = await PMAssessmentService(db_session)._calc_code_review_quality(
        seed_project.id, 30
    )
    assert score == 0.0
    assert "覆盖率" in evidence


@pytest.mark.asyncio
async def test_code_review_quality_falls_back_on_error(
    db_session, seed_project, monkeypatch
):
    class Boom:
        def __init__(self, *_args):
            raise RuntimeError("git unavailable")

    monkeypatch.setattr("app.metrics.git_metrics.GitMetricsCalculator", Boom)
    score, evidence = await PMAssessmentService(db_session)._calc_code_review_quality(
        seed_project.id, 30
    )
    assert score == 70.0
    assert "Git" in evidence


@pytest.mark.asyncio
async def test_team_collaboration_without_linked_team(db_session, seed_project):
    score, evidence = await PMAssessmentService(db_session)._calc_team_collaboration(
        seed_project.id, 30
    )
    assert score == 70.0
    assert "团队" in evidence


# ---------------------------------------------------------------------------
# process_compliance
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_process_compliance_no_sprints(db_session, seed_project):
    score, _ = await PMAssessmentService(db_session)._calc_process_compliance(
        seed_project.id, 30
    )
    assert score == 70.0


@pytest.mark.asyncio
async def test_process_compliance_partial(db_session, seed_project):
    db_session.add_all(
        [
            Sprint(
                project_id=seed_project.id, name="ok",
                status=SprintStatus.completed.value,
                start_date=date(2026, 1, 1), end_date=date(2026, 1, 14),
            ),
            Sprint(project_id=seed_project.id, name="undated", status=SprintStatus.active.value),
        ]
    )
    await db_session.flush()
    score, evidence = await PMAssessmentService(db_session)._calc_process_compliance(
        seed_project.id, 30
    )
    assert score == 50.0
    assert "1/2" in evidence


# ---------------------------------------------------------------------------
# risk_response
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_risk_response_no_alerts(db_session, seed_project):
    score, evidence = await PMAssessmentService(db_session)._calc_risk_response(
        seed_project.id, 30
    )
    assert score == 85.0
    assert "默认" in evidence


@pytest.mark.asyncio
async def test_risk_response_partial_resolution(db_session, seed_project):
    db_session.add_all(
        [
            RiskAlert(
                project_id=seed_project.id, risk_type="schedule", severity="high",
                title="r1", description="d1", evidence="e1",
                status=RiskAlertStatus.resolved.value,
            ),
            RiskAlert(
                project_id=seed_project.id, risk_type="quality", severity="low",
                title="r2", description="d2", evidence="e2",
                status=RiskAlertStatus.active.value,
            ),
        ]
    )
    await db_session.flush()
    score, evidence = await PMAssessmentService(db_session)._calc_risk_response(
        seed_project.id, 30
    )
    assert score == 50.0
    assert "1/2" in evidence


# ---------------------------------------------------------------------------
# innovation_improvement
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_innovation_improvement_counts_rules_and_pages(
    db_session, seed_user, seed_project
):
    db_session.add_all(
        [
            AutomationRule(
                project_id=seed_project.id, name="r1",
                trigger="status_changed", action="notify_owner", is_active=True,
            ),
            AutomationRule(
                project_id=seed_project.id, name="r2",
                trigger="status_changed", action="notify_owner", is_active=False,
            ),
        ]
    )
    space = WikiSpace(project_id=seed_project.id, name="space")
    db_session.add(space)
    await db_session.flush()
    db_session.add_all(
        [
            WikiPage(space_id=space.id, title=f"p{i}", author_id=seed_user.id)
            for i in range(3)
        ]
    )
    await db_session.flush()
    score, evidence = await PMAssessmentService(db_session)._calc_innovation_improvement(
        seed_project.id, 30
    )
    # base 60 + 5 (one active rule) + 6 (3 pages * 2) = 71
    assert score == 71.0
    assert "自动化规则: 1" in evidence


# ---------------------------------------------------------------------------
# dispatch and record lifecycle
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_unknown_rule_returns_zero(db_session, seed_project):
    score, evidence = await PMAssessmentService(db_session)._compute_auto_score(
        "does_not_exist", seed_project.id, 30
    )
    assert score == 0.0
    assert "未实现" in evidence


@pytest.mark.asyncio
async def test_auto_score_without_dimensions_raises(db_session, seed_user, seed_project):
    template = AssessmentTemplate(name="empty")
    db_session.add(template)
    await db_session.flush()
    record = AssessmentRecord(
        template_id=template.id,
        project_id=seed_project.id,
        pm_user_id=seed_user.id,
        status=AssessmentStatus.draft.value,
    )
    db_session.add(record)
    await db_session.flush()
    with pytest.raises(ValueError, match="维度评分"):
        await PMAssessmentService(db_session).auto_score(record.id)


@pytest.mark.asyncio
async def test_auto_score_manual_override_and_zero_weight(
    db_session, seed_user, seed_project
):
    record = await _record_with_rules(
        db_session, seed_user, seed_project, ["risk_response"], weight=0.0
    )
    record.dimension_scores[0].manual_score = 88.0

    result = await PMAssessmentService(db_session).auto_score(record.id)
    # Zero total weight normalizes to 0 -> level D, manual score kept on row.
    assert result.status == AssessmentStatus.completed.value
    assert result.dimension_scores[0].score == 88.0
    assert result.level == "待改进 (D)"


@pytest.mark.asyncio
async def test_auto_score_missing_record(db_session):
    with pytest.raises(ValueError, match="考核记录不存在"):
        await PMAssessmentService(db_session).auto_score(uuid.uuid4())


# ---------------------------------------------------------------------------
# ranking
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pm_ranking_with_period_filters(db_session, seed_user, seed_project):
    record = await _record_with_rules(
        db_session, seed_user, seed_project, ["risk_response"]
    )
    record.status = AssessmentStatus.completed.value
    record.total_score = 92.5
    record.period_start = "2026-06-01"
    record.period_end = "2026-06-30"
    await db_session.flush()

    service = PMAssessmentService(db_session)
    rankings = await service.get_pm_ranking(
        period_start="2026-06-01", period_end="2026-06-30"
    )
    assert len(rankings) == 1
    assert rankings[0]["avg_score"] == 92.5
    assert rankings[0]["level"] == "卓越 (S)"

    # Period that excludes the record.
    rankings = await service.get_pm_ranking(period_start="2026-07-01")
    assert rankings == []
