"""Learned constraints: capture, inject, archive (K01, R25)."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.context import ai_context_manager
from app.knowledge.learned_constraints import (
    LearnedConstraintCreate,
    archive_constraint,
    capture_rejection_constraint,
    format_constraints_as_rules,
    get_context_constraints,
    list_active_constraints,
)
from app.models.learned_constraint import ConstraintCategory, ConstraintStatus


@pytest.fixture(autouse=True)
def _clear_context_cache():
    ai_context_manager._cache.clear()
    yield
    ai_context_manager._cache.clear()


@pytest.mark.asyncio
async def test_rejection_feedback_persists_as_active_constraint(
    db_session: AsyncSession, seed_user, seed_project
):
    from app.models.work_item import WorkItem, WorkItemStatus

    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="rejection source",
        status=WorkItemStatus.in_progress.value,
    )
    db_session.add(item)
    await db_session.flush()

    constraint = await capture_rejection_constraint(
        db_session,
        project_id=seed_project.id,
        data=LearnedConstraintCreate(
            category=ConstraintCategory.code_style,
            constraint_text="禁止使用全局变量保存请求状态",
            anti_pattern_example="global request_state = {}",
            source_work_item_id=item.id,
        ),
    )
    await db_session.commit()

    active = await list_active_constraints(db_session, seed_project.id)
    assert len(active) == 1
    assert active[0].id == constraint.id
    assert active[0].status == ConstraintStatus.active.value
    assert active[0].source_work_item_id == item.id


@pytest.mark.asyncio
async def test_constraint_appears_in_agent_context(db_session, seed_project):
    await capture_rejection_constraint(
        db_session,
        project_id=seed_project.id,
        data=LearnedConstraintCreate(
            category=ConstraintCategory.security,
            constraint_text="禁止硬编码密钥，必须使用环境变量",
        ),
    )
    await db_session.commit()

    context = await ai_context_manager.get_project_context(db_session, seed_project.id)
    assert any("硬编码密钥" in rule for rule in context["learned_constraints"])
    rules = await get_context_constraints(db_session, seed_project.id)
    assert rules and "[security]" in rules[0]


@pytest.mark.asyncio
async def test_archived_constraints_are_excluded(db_session, seed_project):
    constraint = await capture_rejection_constraint(
        db_session,
        project_id=seed_project.id,
        data=LearnedConstraintCreate(constraint_text="旧规则"),
    )
    await db_session.commit()
    await archive_constraint(db_session, constraint.id)
    await db_session.commit()

    active = await list_active_constraints(db_session, seed_project.id)
    assert active == []


@pytest.mark.asyncio
async def test_empty_constraint_text_rejected(db_session, seed_project):
    with pytest.raises(ValueError, match="constraint_text"):
        await capture_rejection_constraint(
            db_session,
            project_id=seed_project.id,
            data=LearnedConstraintCreate(constraint_text="   "),
        )


def test_format_rules_includes_category_and_anti_pattern():
    from datetime import datetime

    c = LearnedConstraintCreate(
        category=ConstraintCategory.performance,
        constraint_text="列表查询必须分页",
        anti_pattern_example="await db.execute(select(User))",
    )
    from app.models.learned_constraint import LearnedConstraint

    row = LearnedConstraint(
        project_id=uuid.uuid4(),
        category=c.category.value,
        constraint_text=c.constraint_text,
        anti_pattern_example=c.anti_pattern_example,
        created_at=datetime.now(),
    )
    rules = format_constraints_as_rules([row])
    assert rules == [
        "[performance] 列表查询必须分页（反面示例：await db.execute(select(User))）"
    ]
