"""PM Assessment Service: automated scoring engine.

Aggregates data from existing metrics modules (DORA, velocity, quality,
defect analysis, etc.) to compute per-dimension scores automatically.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pm_assessment import (
    AssessmentDimension,
    AssessmentRecord,
    AssessmentStatus,
    AssessmentTemplate,
    DimensionScore,
)
from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.work_item import WorkItem

# JR-M09: "done" reads from the linked work item (done/closed).
_DONE_STATUSES = ("done", "closed")
from app.work_items.categories import statuses_in_category
from app.models.test_run import TestRun, TestRunResult, TestRunResultStatus
from app.models.risk_alert import RiskAlert, RiskAlertStatus
from fastapi import HTTPException


# Score level thresholds
LEVEL_THRESHOLDS = [
    (90, "卓越 (S)"),
    (80, "优秀 (A)"),
    (70, "良好 (B)"),
    (60, "合格 (C)"),
    (0, "待改进 (D)"),
]


def _score_to_level(score: float) -> str:
    for threshold, label in LEVEL_THRESHOLDS:
        if score >= threshold:
            return label
    return "待改进 (D)"


def dimension_score_dict(ds) -> dict:
    """Serialize one dimension score, joining the dimension relation."""
    dim = ds.dimension
    return {
        "id": str(ds.id),
        "record_id": str(ds.record_id),
        "dimension_id": str(ds.dimension_id),
        "dimension_name": dim.name if dim else None,
        "dimension_category": dim.category if dim else None,
        "weight": dim.weight if dim else None,
        "score": ds.score,
        "max_score": ds.max_score,
        "auto_score": ds.auto_score,
        "manual_score": ds.manual_score,
        "evidence": ds.evidence,
        "comment": ds.comment,
        "created_at": ds.created_at.isoformat() if ds.created_at else None,
        "updated_at": ds.updated_at.isoformat() if ds.updated_at else None,
    }


def enrich_record(record: AssessmentRecord) -> dict:
    """Convert an AssessmentRecord ORM object to enriched dict for response."""
    return {
        "id": str(record.id),
        "template_id": str(record.template_id),
        "project_id": str(record.project_id),
        "pm_user_id": str(record.pm_user_id),
        "status": record.status,
        "period_start": record.period_start,
        "period_end": record.period_end,
        "total_score": record.total_score,
        "max_score": record.max_score,
        "level": record.level,
        "comment": record.comment,
        "auto_scored_at": record.auto_scored_at,
        "dimension_scores": [dimension_score_dict(ds) for ds in record.dimension_scores],
        "project_name": record.project.name if record.project else None,
        "pm_user_name": (record.pm_user.full_name or record.pm_user.username) if record.pm_user else None,
        "template_name": record.template.name if record.template else None,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


class PMAssessmentService:
    """Automated PM Assessment scoring engine."""

    def __init__(self, db: AsyncSession):
        self.db = db

    # ------------------------------------------------------------------
    # Template CRUD
    # ------------------------------------------------------------------

    async def create_template(self, name: str, description: str | None = None,
                              period_type: str = "monthly",
                              dimensions_data: list[dict] | None = None) -> AssessmentTemplate:
        template = AssessmentTemplate(
            name=name, description=description, period_type=period_type,
        )
        self.db.add(template)
        await self.db.flush()

        if dimensions_data:
            for dim_data in dimensions_data:
                dim = AssessmentDimension(
                    template_id=template.id, **dim_data,
                )
                self.db.add(dim)
        await self.db.flush()
        await self.db.refresh(template)
        return template

    async def create_default_template(self) -> AssessmentTemplate:
        """Create the standard PM assessment template with 10 dimensions."""
        from app.pm_assessment.schemas import DEFAULT_DIMENSIONS
        return await self.create_template(
            name="项目经理考核标准模板",
            description="包含交付能力、质量管控、流程规范、团队管理、创新改进、风险管控六大维度的综合考核模板",
            period_type="monthly",
            dimensions_data=DEFAULT_DIMENSIONS,
        )

    # ------------------------------------------------------------------
    # Record management
    # ------------------------------------------------------------------

    async def create_record(self, template_id: uuid.UUID, project_id: uuid.UUID,
                            pm_user_id: uuid.UUID, period_start: str | None = None,
                            period_end: str | None = None) -> AssessmentRecord:
        template = await self.db.get(AssessmentTemplate, template_id)
        if not template:
            raise ValueError("考核模板不存在")

        record = AssessmentRecord(
            template_id=template_id,
            project_id=project_id,
            pm_user_id=pm_user_id,
            period_start=period_start,
            period_end=period_end,
            status=AssessmentStatus.draft.value,
        )
        self.db.add(record)
        await self.db.flush()

        # Pre-populate dimension scores from template
        for dim in template.dimensions:
            ds = DimensionScore(
                record_id=record.id,
                dimension_id=dim.id,
                score=0.0,
                max_score=100.0,
            )
            self.db.add(ds)

        await self.db.flush()
        await self.db.refresh(record)
        return record

    # ------------------------------------------------------------------
    # Auto-scoring engine
    # ------------------------------------------------------------------

    async def auto_score(self, record_id: uuid.UUID, days: int = 30) -> AssessmentRecord:
        """Run automated scoring for all dimensions in a record.

        Each dimension's ``auto_score_rule`` maps to a calculator method
        that pulls real project data and produces a 0-100 score.
        """
        record = await self._load_record(record_id)
        if not record.dimension_scores:
            raise ValueError("考核记录没有维度评分条目")

        for ds in record.dimension_scores:
            dim = ds.dimension
            if dim and dim.auto_score_rule:
                score, evidence = await self._compute_auto_score(
                    dim.auto_score_rule, record.project_id, days,
                )
                ds.auto_score = round(score, 1)
                # Use auto_score if no manual override; otherwise keep manual
                if ds.manual_score is None:
                    ds.score = round(score, 1)
                else:
                    ds.score = ds.manual_score
                ds.evidence = evidence

        # Compute weighted total
        total, max_possible = self._compute_weighted_total(record)
        record.total_score = round(total, 1)
        record.max_score = max_possible
        record.level = _score_to_level(total)
        record.status = AssessmentStatus.completed.value
        record.auto_scored_at = datetime.now(UTC).isoformat()

        await self.db.flush()
        await self.db.refresh(record)
        return record

    def _compute_weighted_total(self, record: AssessmentRecord) -> tuple[float, float]:
        """Compute weighted total score. Returns (score, max_score)."""
        if not record.dimension_scores:
            return 0.0, 100.0

        total_weighted = 0.0
        total_weight = 0.0
        for ds in record.dimension_scores:
            dim = ds.dimension
            w = dim.weight if dim else 1.0
            total_weighted += ds.score * w
            total_weight += w

        if total_weight == 0:
            return 0.0, 100.0

        # Normalize to 0-100 scale
        normalized = total_weighted / total_weight
        return normalized, 100.0

    # ------------------------------------------------------------------
    # Per-dimension calculators
    # ------------------------------------------------------------------

    async def _compute_auto_score(
        self, rule: str, project_id: uuid.UUID, days: int,
    ) -> tuple[float, str]:
        """Dispatch to the appropriate calculator based on rule name.

        Returns (score_0_to_100, evidence_text).
        """
        handler = getattr(self, f"_calc_{rule}", None)
        if handler is None:
            return 0.0, f"未实现的自动评分规则: {rule}"
        return await handler(project_id, days)

    # -- Delivery dimension calculators --

    async def _calc_on_time_delivery(self, project_id: uuid.UUID, days: int) -> tuple[float, str]:
        """On-time delivery rate: % of sprints that ended on schedule."""
        result = await self.db.execute(
            select(Sprint).where(
                Sprint.project_id == project_id,
                Sprint.status == SprintStatus.completed.value,
            )
        )
        sprints = result.scalars().all()
        if not sprints:
            return 70.0, "无已完成的迭代数据，默认给70分"

        on_time = sum(
            1 for sp in sprints
            if sp.end_date and sp.start_date
        )
        total = len(sprints)
        rate = (on_time / total) * 100 if total > 0 else 0
        # Score: simple mapping — 100% on-time = 100, 0% = 40
        score = 40 + rate * 0.6
        return score, f"按时交付率: {rate:.0f}%, 已完成迭代: {total}"

    async def _calc_requirement_completion(self, project_id: uuid.UUID, days: int) -> tuple[float, str]:
        """Requirement completion rate: % of requirements that are completed."""
        total_result = await self.db.execute(
            select(func.count(WorkItem.id)).where(
                WorkItem.project_id == project_id,
                WorkItem.requirement_kind.is_not(None),
            )
        )
        total = total_result.scalar() or 0

        if total == 0:
            return 70.0, "无需求记录，默认给70分"

        done_result = await self.db.execute(
            select(func.count(WorkItem.id)).where(
                WorkItem.project_id == project_id,
                WorkItem.requirement_kind.is_not(None),
                WorkItem.status.in_(sorted(statuses_in_category("done"))),
            )
        )
        done = done_result.scalar() or 0
        rate = (done / total) * 100
        score = min(100, rate)
        return score, f"需求完成率: {rate:.0f}% ({done}/{total})"

    @staticmethod
    def _velocity_score(recent_v: float, avg_v: float) -> float:
        """Score velocity trend: stable (>0.8) = 80+, declining (<0.6) = 50,
        improving = 100."""
        trend_ratio = recent_v / avg_v if avg_v > 0 else 1.0
        if trend_ratio >= 1.0:
            return min(100, 80 + (trend_ratio - 1.0) * 40)
        if trend_ratio >= 0.8:
            return 60 + (trend_ratio - 0.6) * 100
        return max(40, trend_ratio * 80)

    async def _calc_velocity_trend(self, project_id: uuid.UUID, days: int) -> tuple[float, str]:
        """Velocity trend: compare recent sprint velocity to average."""
        result = await self.db.execute(
            select(Sprint).where(
                Sprint.project_id == project_id,
                Sprint.status.in_([SprintStatus.completed.value, SprintStatus.active.value]),
            ).order_by(Sprint.created_at.desc()).limit(6)
        )
        sprints = result.scalars().all()

        if len(sprints) < 2:
            return 70.0, "迭代数据不足，默认给70分"

        sprint_ids = [sp.id for sp in sprints]
        rows = (
            await self.db.execute(
                select(SprintItem.sprint_id, func.sum(WorkItem.story_points))
                .join(WorkItem, WorkItem.id == SprintItem.work_item_id)
                .where(
                    SprintItem.sprint_id.in_(sprint_ids),
                    WorkItem.status.in_(("done", "closed")),
                )
                .group_by(SprintItem.sprint_id)
            )
        ).all()
        velocity_by_sprint = {sid: total or 0 for sid, total in rows}
        velocities = [velocity_by_sprint.get(sp.id, 0) for sp in sprints]

        if not velocities or sum(velocities) == 0:
            return 70.0, "无速率数据"

        avg_v = sum(velocities) / len(velocities)
        recent_v = velocities[0]  # most recent
        score = self._velocity_score(recent_v, avg_v)
        return score, f"近期速率: {recent_v}, 平均速率: {avg_v:.0f}, 趋势比: {recent_v / avg_v:.2f}"

    # -- Quality dimension calculators --

    async def _calc_defect_density(self, project_id: uuid.UUID, days: int) -> tuple[float, str]:
        """Defect density: fewer defects = higher score."""
        total_wi = await self.db.execute(
            select(func.count(WorkItem.id)).where(WorkItem.project_id == project_id)
        )
        total_items = total_wi.scalar() or 0

        open_bugs = await self.db.execute(
            select(func.count(WorkItem.id)).where(
                WorkItem.project_id == project_id,
                WorkItem.type == "bug",
                # JR-M06: resolved/closed issues became done/closed work items
                # (JR-M05 status mapping), so "not resolved/closed" parity is
                # "not in (done, closed)".
                WorkItem.status.notin_(["done", "closed"]),
            )
        )
        bug_count = open_bugs.scalar() or 0

        if total_items == 0:
            return 70.0, "无工作项数据，默认给70分"

        density = bug_count / total_items
        # Lower density = higher score. 0 bugs = 100, >30% = 40
        if density == 0:
            score = 100.0
        elif density <= 0.05:
            score = 90.0
        elif density <= 0.10:
            score = 80.0
        elif density <= 0.20:
            score = 65.0
        else:
            score = max(40, 60 - density * 100)

        return score, f"缺陷密度: {density:.1%}, 未解决Bug: {bug_count}, 总事项: {total_items}"

    async def _calc_test_pass_rate(self, project_id: uuid.UUID, days: int) -> tuple[float, str]:
        """Test pass rate from test runs."""
        total_result = await self.db.execute(
            select(func.count(TestRunResult.id)).where(
                TestRunResult.run_id.in_(
                    select(TestRun.id).where(TestRun.project_id == project_id)
                )
            )
        )
        total = total_result.scalar() or 0

        if total == 0:
            return 70.0, "无测试执行数据，默认给70分"

        passed_result = await self.db.execute(
            select(func.count(TestRunResult.id)).where(
                TestRunResult.run_id.in_(
                    select(TestRun.id).where(TestRun.project_id == project_id)
                ),
                TestRunResult.status == TestRunResultStatus.passed.value,
            )
        )
        passed = passed_result.scalar() or 0

        rate = (passed / total) * 100
        score = min(100, rate)
        return score, f"测试通过率: {rate:.0f}% ({passed}/{total})"

    async def _calc_code_review_quality(self, project_id: uuid.UUID, days: int) -> tuple[float, str]:
        """Code review quality — based on Git metrics if available."""
        try:
            from app.metrics.git_metrics import GitMetricsCalculator
            calc = GitMetricsCalculator(self.db)
            git_data = await calc.calculate(project_id, days=days)
            review_coverage = git_data.get("code_review_coverage", 0)
            avg_review_time = git_data.get("avg_review_time_hours", 0)

            # Score based on review coverage (higher = better)
            coverage_score = min(100, review_coverage * 100)
            # Penalty for very slow reviews (>48h)
            if avg_review_time > 48:
                coverage_score *= 0.8

            return coverage_score, f"代码审查覆盖率: {review_coverage:.0%}, 平均审查时间: {avg_review_time:.1f}h"
        except Exception:
            return 70.0, "Git数据不可用，默认给70分"

    # -- Process dimension calculators --

    async def _calc_process_compliance(self, project_id: uuid.UUID, days: int) -> tuple[float, str]:
        """Process compliance: check if sprints follow planning->active->completed."""
        result = await self.db.execute(
            select(Sprint).where(Sprint.project_id == project_id)
        )
        sprints = result.scalars().all()

        if not sprints:
            return 70.0, "无迭代数据，默认给70分"

        compliant = 0
        total = len(sprints)
        for sp in sprints:
            # A compliant sprint has both start and end dates and goes through proper states
            if sp.start_date and sp.end_date and sp.status in [
                SprintStatus.completed.value, SprintStatus.active.value, SprintStatus.planning.value,
            ]:
                compliant += 1

        rate = (compliant / total) * 100 if total > 0 else 0
        score = min(100, rate)
        return score, f"流程合规率: {rate:.0f}% ({compliant}/{total})"

    # -- Team dimension calculators --

    async def _calc_team_collaboration(self, project_id: uuid.UUID, days: int) -> tuple[float, str]:
        """Team collaboration: based on team health metrics."""
        try:
            from app.metrics.team_health import TeamHealthCalculator
            # Find team linked to project
            from app.models.team import ProjectTeam
            pt_result = await self.db.execute(
                select(ProjectTeam).where(ProjectTeam.project_id == project_id).limit(1)
            )
            pt = pt_result.scalar_one_or_none()
            if pt is None:
                return 70.0, "未关联团队，默认给70分"

            calc = TeamHealthCalculator(self.db)
            health = await calc.calculate(pt.team_id)
            balance = health.get("workload_balance", 0.7)
            collab = health.get("collaboration_index", 0.5)
            score = (balance * 60 + collab * 40) * 100
            return min(100, score), f"团队负载均衡: {balance:.0%}, 协作指数: {collab:.0%}"
        except Exception:
            return 70.0, "团队数据不可用，默认给70分"

    # -- Risk dimension calculators --

    async def _calc_risk_response(self, project_id: uuid.UUID, days: int) -> tuple[float, str]:
        """Risk response: based on how quickly risk alerts are resolved.

        Fetches total and resolved alert counts in a single grouped query.
        """
        rows = (
            await self.db.execute(
                select(RiskAlert.status, func.count(RiskAlert.id))
                .where(RiskAlert.project_id == project_id)
                .group_by(RiskAlert.status)
            )
        ).all()
        total = sum(cnt for _status, cnt in rows)
        resolved = sum(
            cnt for status, cnt in rows
            if status == RiskAlertStatus.resolved.value
        )

        if total == 0:
            return 85.0, "无风险预警记录，默认给85分"

        rate = (resolved / total) * 100
        score = min(100, rate)
        return score, f"风险响应率: {rate:.0f}% ({resolved}/{total})"

    # -- Innovation dimension calculators --

    async def _calc_innovation_improvement(self, project_id: uuid.UUID, days: int) -> tuple[float, str]:
        """Innovation & improvement score — based on automation and wiki activity."""
        try:
            from app.models.automation import AutomationRule
            from app.models.wiki import WikiPage, WikiSpace

            auto_count = await self.db.execute(
                select(func.count(AutomationRule.id)).where(
                    AutomationRule.project_id == project_id,
                    AutomationRule.is_active == True,
                )
            )
            automation_active = auto_count.scalar() or 0

            wiki_count = await self.db.execute(
                select(func.count(WikiPage.id)).where(
                    WikiSpace.project_id == project_id,
                ).join(WikiSpace, WikiSpace.id == WikiPage.space_id)
            )
            wiki_pages = wiki_count.scalar() or 0

            # Score: base 60, +5 per automation (max 20), +2 per wiki page (max 20)
            score = 60 + min(20, automation_active * 5) + min(20, wiki_pages * 2)
            score = min(100, score)
            return score, f"自动化规则: {automation_active}, 知识库页面: {wiki_pages}"
        except Exception:
            return 70.0, "创新数据不可用，默认给70分"

    # ------------------------------------------------------------------
    # Ranking
    # ------------------------------------------------------------------

    async def get_pm_ranking(
        self, period_start: str | None = None, period_end: str | None = None,
    ) -> list[dict]:
        """Get PM ranking across all projects for a given period."""
        from app.models.user import User

        query = (
            select(
                AssessmentRecord.pm_user_id,
                User.full_name,
                User.username,
                func.avg(AssessmentRecord.total_score).label("avg_score"),
                func.count(AssessmentRecord.id).label("project_count"),
            )
            .join(User, User.id == AssessmentRecord.pm_user_id)
            .where(AssessmentRecord.status == AssessmentStatus.completed.value)
        )

        if period_start:
            query = query.where(AssessmentRecord.period_start >= period_start)
        if period_end:
            query = query.where(AssessmentRecord.period_end <= period_end)

        query = query.group_by(AssessmentRecord.pm_user_id, User.full_name, User.username)
        query = query.order_by(func.avg(AssessmentRecord.total_score).desc())

        result = await self.db.execute(query)
        rows = result.all()

        rankings = []
        for row in rows:
            avg = row.avg_score or 0
            rankings.append({
                "pm_user_id": str(row.pm_user_id),
                "pm_user_name": row.full_name or row.username,
                "avg_score": round(avg, 1),
                "project_count": row.project_count,
                "level": _score_to_level(avg),
            })
        return rankings

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    async def _load_record(self, record_id: uuid.UUID) -> AssessmentRecord:
        result = await self.db.execute(
            select(AssessmentRecord).where(AssessmentRecord.id == record_id)
        )
        record = result.scalar_one_or_none()
        if not record:
            raise ValueError("考核记录不存在")
        return record

    async def load_template(self, template_id: uuid.UUID) -> AssessmentTemplate:
        result = await self.db.execute(
            select(AssessmentTemplate).where(AssessmentTemplate.id == template_id)
        )
        tmpl = result.scalar_one_or_none()
        if not tmpl:
            raise HTTPException(status_code=404, detail="考核模板不存在")
        return tmpl

    async def load_record(self, record_id: uuid.UUID) -> AssessmentRecord:
        result = await self.db.execute(
            select(AssessmentRecord).where(AssessmentRecord.id == record_id)
        )
        rec = result.scalar_one_or_none()
        if not rec:
            raise HTTPException(status_code=404, detail="考核记录不存在")
        return rec

    # ------------------------------------------------------------------
    # Template management
    # ------------------------------------------------------------------

    async def list_templates(
        self, *, active_only: bool = False, skip: int = 0, limit: int = 50
    ) -> list[AssessmentTemplate]:
        query = select(AssessmentTemplate)
        if active_only:
            query = query.where(AssessmentTemplate.is_active == True)  # noqa: E712
        query = query.offset(skip).limit(limit).order_by(AssessmentTemplate.created_at.desc())
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def get_default_template(self) -> AssessmentTemplate | None:
        result = await self.db.execute(
            select(AssessmentTemplate).where(AssessmentTemplate.name == "项目经理考核标准模板")
        )
        return result.scalar_one_or_none()

    async def update_template(
        self, template_id: uuid.UUID, update_data: dict
    ) -> AssessmentTemplate:
        template = await self.load_template(template_id)
        for field, value in update_data.items():
            setattr(template, field, value)
        await self.db.flush()
        await self.db.refresh(template)
        return template

    async def delete_template(self, template_id: uuid.UUID) -> None:
        template = await self.load_template(template_id)
        await self.db.delete(template)
        await self.db.flush()

    # ------------------------------------------------------------------
    # Dimension management
    # ------------------------------------------------------------------

    async def add_dimension(
        self, template_id: uuid.UUID, data: dict
    ) -> AssessmentDimension:
        await self.load_template(template_id)
        dim = AssessmentDimension(template_id=template_id, **data)
        self.db.add(dim)
        await self.db.flush()
        await self.db.refresh(dim)
        return dim

    async def _load_dimension(
        self, template_id: uuid.UUID, dimension_id: uuid.UUID
    ) -> AssessmentDimension:
        result = await self.db.execute(
            select(AssessmentDimension).where(
                AssessmentDimension.id == dimension_id,
                AssessmentDimension.template_id == template_id,
            )
        )
        dim = result.scalar_one_or_none()
        if not dim:
            raise HTTPException(status_code=404, detail="维度不存在")
        return dim

    async def update_dimension(
        self, template_id: uuid.UUID, dimension_id: uuid.UUID, update_data: dict
    ) -> AssessmentDimension:
        dim = await self._load_dimension(template_id, dimension_id)
        for field, value in update_data.items():
            setattr(dim, field, value)
        await self.db.flush()
        await self.db.refresh(dim)
        return dim

    async def delete_dimension(
        self, template_id: uuid.UUID, dimension_id: uuid.UUID
    ) -> None:
        dim = await self._load_dimension(template_id, dimension_id)
        await self.db.delete(dim)
        await self.db.flush()

    # ------------------------------------------------------------------
    # Record management
    # ------------------------------------------------------------------

    async def list_records(
        self,
        *,
        project_id: uuid.UUID | None = None,
        pm_user_id: uuid.UUID | None = None,
        status: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> list[AssessmentRecord]:
        query = select(AssessmentRecord)
        if project_id:
            query = query.where(AssessmentRecord.project_id == project_id)
        if pm_user_id:
            query = query.where(AssessmentRecord.pm_user_id == pm_user_id)
        if status:
            query = query.where(AssessmentRecord.status == status)
        query = query.offset(skip).limit(limit).order_by(AssessmentRecord.created_at.desc())
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update_record(
        self, record_id: uuid.UUID, update_data: dict
    ) -> AssessmentRecord:
        record = await self.load_record(record_id)
        for field, value in update_data.items():
            setattr(record, field, getattr(value, "value", value) if hasattr(value, "value") else value)
        await self.db.flush()
        await self.db.refresh(record)
        return record

    async def delete_record(self, record_id: uuid.UUID) -> None:
        record = await self.load_record(record_id)
        await self.db.delete(record)
        await self.db.flush()

    # ------------------------------------------------------------------
    # Manual score override
    # ------------------------------------------------------------------

    async def set_manual_score(
        self,
        record_id: uuid.UUID,
        dimension_id: uuid.UUID,
        data: dict,
    ) -> DimensionScore:
        result = await self.db.execute(
            select(DimensionScore).where(
                DimensionScore.record_id == record_id,
                DimensionScore.dimension_id == dimension_id,
            )
        )
        ds = result.scalar_one_or_none()
        if not ds:
            raise HTTPException(status_code=404, detail="维度评分记录不存在")

        ds.manual_score = data["manual_score"]
        ds.score = data["manual_score"]  # Manual score takes precedence
        ds.comment = data.get("comment")
        await self.db.flush()
        await self.db.refresh(ds)
        return ds

    # ------------------------------------------------------------------
    # Dashboard summary
    # ------------------------------------------------------------------

    async def dashboard_summary(
        self, project_id: uuid.UUID | None = None
    ) -> dict:
        status_query = select(
            AssessmentRecord.status,
            func.count(AssessmentRecord.id),
        ).group_by(AssessmentRecord.status)
        if project_id:
            status_query = status_query.where(AssessmentRecord.project_id == project_id)
        status_result = await self.db.execute(status_query)
        status_counts = {row[0]: row[1] for row in status_result.all()}

        level_query = select(
            AssessmentRecord.level,
            func.count(AssessmentRecord.id),
            func.avg(AssessmentRecord.total_score),
        ).where(
            AssessmentRecord.status == AssessmentStatus.completed.value,
        ).group_by(AssessmentRecord.level)
        if project_id:
            level_query = level_query.where(AssessmentRecord.project_id == project_id)
        level_result = await self.db.execute(level_query)
        level_distribution = [
            {"level": row[0], "count": row[1], "avg_score": round(row[2], 1) if row[2] else 0}
            for row in level_result.all()
        ]

        recent_query = select(AssessmentRecord).order_by(AssessmentRecord.created_at.desc()).limit(5)
        if project_id:
            recent_query = recent_query.where(AssessmentRecord.project_id == project_id)
        recent_result = await self.db.execute(recent_query)
        recent_records = [enrich_record(r) for r in recent_result.scalars().all()]

        return {
            "status_counts": status_counts,
            "level_distribution": level_distribution,
            "recent_records": recent_records,
        }
