"""Registry and enforcement for project-scoped AI capabilities."""

from __future__ import annotations

from dataclasses import dataclass
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project


@dataclass(frozen=True)
class AIFeature:
    id: str
    name: str
    description: str


AI_FEATURES: tuple[AIFeature, ...] = (
    AIFeature("requirement.create", "需求创建", "从文本生成事项草稿"),
    AIFeature("requirement.refine", "需求完善", "生成事项字段完善草稿"),
    AIFeature("requirement.decompose", "需求拆分", "生成子事项与验收标准草稿"),
    AIFeature("assistant", "AI 助手", "项目上下文问答与分析"),
    AIFeature("duplicate.detect", "重复提示", "提示相似事项"),
    AIFeature("search.semantic", "自然语言搜索", "使用自然语言查找事项"),
    AIFeature("work_item.triage", "事项分诊", "生成事项分类与分派建议"),
    AIFeature("test.draft", "测试草稿", "生成测试用例草稿"),
    AIFeature("project.plan", "项目规划", "生成项目规划草稿"),
    AIFeature("report.summary", "报表摘要", "生成管理报表摘要"),
    AIFeature("report.draft", "管理报告草稿", "生成有权威数据和事项引用的站会、周报与回顾草稿"),
)
FEATURE_BY_ID = {feature.id: feature for feature in AI_FEATURES}


def is_feature_enabled(project: Project, feature_id: str) -> bool:
    """Missing settings keep existing projects enabled by default."""
    settings = project.ai_settings or {}
    enabled = settings.get("enabled_features", {}) if isinstance(settings, dict) else {}
    return enabled.get(feature_id, True) is not False


def ensure_feature_registered(feature_id: str) -> None:
    if feature_id not in FEATURE_BY_ID:
        raise ValueError(f"ai_feature_not_registered:{feature_id}")


async def ensure_ai_feature_enabled(
    db: AsyncSession, project_id: uuid.UUID, feature_id: str,
) -> Project:
    ensure_feature_registered(feature_id)
    project = await db.scalar(select(Project).where(Project.id == project_id).execution_options(populate_existing=True))
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="项目不存在")
    if not is_feature_enabled(project, feature_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "ai_feature_disabled", "feature_id": feature_id},
        )
    return project
