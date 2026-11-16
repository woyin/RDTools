"""Deleting a board or a sprint must not fail on its derived history.

A board keeps its card-move history, a sprint keeps its daily snapshots.
Both are derived data owned by the parent, so the delete removes them in the
same transaction instead of failing on the foreign key (T16).
"""

import uuid
from datetime import date

import pytest
from sqlalchemy import select

from app.lean_kanban.service import delete_board
from app.models.lean_kanban import KanbanBoard, KanbanCardMove, KanbanColumn
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem
from app.models.sprint_snapshot import SprintSnapshot
from app.models.team import ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem
from app.sprints.router import delete_sprint


def unique_text(prefix: str) -> str:
    return prefix + uuid.uuid4().hex[:8]


async def _owner_with_project(db):
    owner = User(username=unique_text('pg-'), email=unique_text('pg-') + '@example.test')
    db.add(owner)
    await db.flush()
    project = Project(
        name=unique_text('PG-'), key=unique_text('G').upper(), owner_id=owner.id
    )
    db.add(project)
    await db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=owner.id))
    await db.flush()
    return owner, project


@pytest.mark.asyncio
async def test_delete_board_with_card_moves(pg_session):
    owner, project = await _owner_with_project(pg_session)
    item = WorkItem(
        title='PG board history',
        project_id=project.id,
        reporter_id=owner.id,
        status='in_progress',
    )
    pg_session.add(item)
    await pg_session.flush()
    board = KanbanBoard(project_id=project.id, name='PG board')
    pg_session.add(board)
    await pg_session.flush()
    pg_session.add(
        KanbanColumn(
            board_id=board.id, name='Doing', status_key='in_progress', sort_order=0
        )
    )
    pg_session.add(
        KanbanCardMove(
            board_id=board.id,
            work_item_id=item.id,
            from_column='needs_triage',
            to_column='in_progress',
            moved_by_id=owner.id,
        )
    )
    await pg_session.flush()
    board_id = board.id

    await delete_board(pg_session, board_id)
    await pg_session.flush()

    assert await pg_session.scalar(select(KanbanBoard.id).where(KanbanBoard.id == board_id)) is None
    assert await pg_session.scalar(
        select(KanbanCardMove.id).where(KanbanCardMove.board_id == board_id)
    ) is None


@pytest.mark.asyncio
async def test_delete_sprint_with_snapshot(pg_session):
    owner, project = await _owner_with_project(pg_session)
    sprint = Sprint(project_id=project.id, name='PG sprint', status='completed')
    pg_session.add(sprint)
    await pg_session.flush()
    item = WorkItem(
        title='PG sprint history',
        project_id=project.id,
        reporter_id=owner.id,
        status='done',
    )
    pg_session.add(item)
    await pg_session.flush()
    pg_session.add(SprintItem(sprint_id=sprint.id, work_item_id=item.id))
    pg_session.add(
        SprintSnapshot(
            sprint_id=sprint.id,
            snapshot_date=date(2026, 1, 1),
            total_items=1,
            completed_items=1,
            total_points=1.0,
            completed_points=1.0,
            remaining_hours=0.0,
            snapshot_items=[
                {
                    'work_item_id': str(item.id),
                    'story_points': 1.0,
                    'category': 'done',
                }
            ],
        )
    )
    await pg_session.flush()
    sprint_id = sprint.id

    await delete_sprint(sprint_id, pg_session, owner)
    await pg_session.flush()

    assert await pg_session.scalar(select(Sprint.id).where(Sprint.id == sprint_id)) is None
    assert await pg_session.scalar(
        select(SprintSnapshot.id).where(SprintSnapshot.sprint_id == sprint_id)
    ) is None
