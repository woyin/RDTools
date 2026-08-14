"""Performance and safety tests for requirement tree assembly."""

import uuid
from datetime import UTC, datetime
from typing import cast

import pytest
from sqlalchemy import select

from app.models.requirement import Requirement
from app.requirements.router import _build_tree


def _flatten(nodes):
    result = []
    for node in nodes:
        result.append(node)
        result.extend(_flatten(node.children))
    return result


@pytest.mark.asyncio
async def test_requirement_tree_builder_handles_deep_tree_linearly(
    db_session, seed_user, seed_project
):
    ids = [uuid.uuid4() for _ in range(100)]
    db_session.add_all(
        [
            Requirement(
                id=item_id,
                project_id=seed_project.id,
                reporter_id=seed_user.id,
                parent_id=ids[index - 1] if index else None,
                title=f"Requirement {index}",
            )
            for index, item_id in enumerate(ids)
        ]
    )
    await db_session.flush()
    rows = list(
        (
            await db_session.execute(
                select(Requirement).where(Requirement.project_id == seed_project.id)
            )
        ).scalars()
    )

    tree = _build_tree(rows)
    flattened = _flatten(tree)
    assert len(flattened) == 100
    assert flattened[0].id == ids[0]
    assert flattened[-1].id == ids[-1]


def test_requirement_tree_builder_ignores_cycles():
    first_id = uuid.uuid4()
    second_id = uuid.uuid4()

    class RequirementStub:
        def __init__(self, item_id, parent_id, title):
            self.id = item_id
            self.parent_id = parent_id
            self.project_id = uuid.uuid4()
            self.work_item_id = None
            self.title = title
            self.description = None
            self.type = "functional"
            self.priority = "medium"
            self.status = "draft"
            self.assignee_id = None
            self.reporter_id = uuid.uuid4()
            self.acceptance_criteria = None
            self.notes = None
            self.business_value = None
            self.value_outcome = None
            self.value_metric = None
            self.stakeholder = None
            self.sort_order = 0
            self.created_at = datetime.now(UTC)
            self.updated_at = self.created_at

    first = RequirementStub(first_id, second_id, "first")
    second = RequirementStub(second_id, first_id, "second")

    tree = _build_tree(cast(list[Requirement], [first, second]), parent_id=first_id)

    assert [node.title for node in tree] == ["second"]
    assert [node.title for node in tree[0].children] == ["first"]
    assert tree[0].children[0].children == []
