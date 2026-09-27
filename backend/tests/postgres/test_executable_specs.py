"""Version-bound manual verification on the production database engine."""

import uuid

import pytest

from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.specs import ExecutableSpecCreate, replace_specs_for_work_item, verify_spec


@pytest.mark.asyncio
async def test_manual_verification_and_content_invalidation(pg_session):
    user = User(username=f"spec-{uuid.uuid4().hex[:8]}", email=f"{uuid.uuid4().hex}@example.test")
    pg_session.add(user)
    await pg_session.flush()
    project = Project(name="spec", key=f"S{uuid.uuid4().hex[:8]}", owner_id=user.id)
    pg_session.add(project)
    await pg_session.flush()
    item = WorkItem(project_id=project.id, reporter_id=user.id, title="spec")
    pg_session.add(item)
    await pg_session.flush()
    common = dict(rule_id=uuid.uuid4(), then_clause="status matches", assertion_type="api_contract", verification_method="manual")
    rules = await replace_specs_for_work_item(pg_session, item.id, [ExecutableSpecCreate(**common, assertion_payload={"path": "/health", "expected": 200})])
    await verify_spec(pg_session, rules[0].id, passed=True)
    await pg_session.commit()
    assert rules[0].last_verified_at is not None
    changed = await replace_specs_for_work_item(pg_session, item.id, [ExecutableSpecCreate(**common, assertion_payload={"path": "/health", "expected": 500})])
    await pg_session.commit()
    assert changed[0].status == "unverified"
    assert changed[0].rule_version == 2
    assert changed[0].last_verified_at is None
