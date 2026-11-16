#!/usr/bin/env python3
"""Insert the deterministic fixture rows the parity corpus expects.

Timestamps and identifiers are fixed so both servers return byte-identical
payloads for read-only cases.
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timedelta

from sqlalchemy import text

from app.core.database import async_session
from app.core.security import pwd_context

USER_ID = "11111111-1111-4111-8111-111111111111"
PROJECT_ID = "22222222-2222-4222-8222-222222222222"
ITEM_ONE = "33333333-3333-4333-8333-333333333333"
ITEM_TWO = "44444444-4444-4444-8444-444444444444"
ITEM_THREE = "55555555-5555-4555-8555-555555555555"
TITLE_ONE = "Parity alpha"
TITLE_TWO = "Parity beta"
TITLE_THREE = "Parity gamma"
USERNAME = "parity-admin"
MEMBER_ID = "66666666-6666-4666-8666-666666666666"
MEMBER_USERNAME = "parity-viewer"
OUTSIDER_ID = "77777777-7777-4777-8777-777777777777"
OUTSIDER_USERNAME = "parity-outsider"
PASSWORD = "ParityPass123!"

# S3 fixtures: a second project, portfolio/team/milestone wiring and the
# type-hierarchy parents the write corpus exercises.
PROJECT_TWO = "88888888-8888-4888-8888-888888888888"
PROJECT_TWO_KEY = "P2K"
PORTFOLIO_ID = "99999999-9999-4999-8999-999999999991"
PORTFOLIO_OTHER = "99999999-9999-4999-8999-999999999992"
TEAM_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1"
TEAM_UNLINKED = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2"
MILESTONE_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb1"
MILESTONE_OTHER = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb2"
INACTIVE_ID = "cccccccc-cccc-4ccc-8ccc-ccccccccccc1"
AGENT_ID = "cccccccc-cccc-4ccc-8ccc-ccccccccccc2"
MISSING_ID = "dddddddd-dddd-4ddd-8ddd-ddddddddddd1"
PARENT_EPIC = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeee1"
PARENT_STORY = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeee2"
PARENT_SUBTASK = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeee3"
CHILD_ONE = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeee4"
EPIC_OTHER = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeee5"
COMPONENT_ONE = "ffffffff-ffff-4fff-8fff-fffffffffff1"
COMPONENT_TWO = "ffffffff-ffff-4fff-8fff-fffffffffff2"
COMPONENT_OTHER = "ffffffff-ffff-4fff-8fff-fffffffffff3"
COMPONENT_DELETED = "ffffffff-ffff-4fff-8fff-fffffffffff4"

# S6 fixtures: a lean board with four columns, one swimlane and a fixed card
# move history so the metrics are byte-stable.
BOARD_ID = "15151515-1515-4151-8151-151515151511"
COL_TODO = "16161616-1616-4161-8161-161616161611"
COL_DOING = "16161616-1616-4161-8161-161616161612"
COL_VALIDATE = "16161616-1616-4161-8161-161616161613"
COL_DONE = "16161616-1616-4161-8161-161616161614"
LANE_ID = "17171717-1717-4171-8171-171717171711"
MOVE_ONE = "18181818-1818-4181-8181-181818181811"
MOVE_TWO = "18181818-1818-4181-8181-181818181812"
MOVE_THREE = "18181818-1818-4181-8181-181818181813"
MOVE_FOUR = "18181818-1818-4181-8181-181818181814"

# S5 fixtures: one project that carries every identity the permission matrix
# exercises (owner, project admin, member, viewer) plus an outsider.
PROJECT_PERM = "12121212-1212-4121-8121-121212121211"
PROJECT_PERM_KEY = "PRM"
PERM_OWNER_ID = "12121212-1212-4121-8121-121212121201"
PERM_OWNER_USERNAME = "parity-owner"
PERM_ADMIN_ID = "12121212-1212-4121-8121-121212121202"
PERM_ADMIN_USERNAME = "parity-project-admin"
PERM_MEMBER_ID = "12121212-1212-4121-8121-121212121203"
PERM_MEMBER_USERNAME = "parity-project-member"
PERM_ITEM = "13131313-1313-4131-8131-131313131311"

# S8 fixtures: in-app notifications (own / other recipient / broadcast) and the
# channels the notification page reads. read_at stays naive, like the model.
NOTIF_MINE_UNREAD = "1c1c1c1c-1c1c-4c1c-8c1c-1c1c1c1c1c01"
NOTIF_MINE_READ = "1c1c1c1c-1c1c-4c1c-8c1c-1c1c1c1c1c02"
NOTIF_OTHER = "1c1c1c1c-1c1c-4c1c-8c1c-1c1c1c1c1c03"
NOTIF_BROADCAST = "1c1c1c1c-1c1c-4c1c-8c1c-1c1c1c1c1c04"
CHANNEL_IN_APP = "1d1d1d1d-1d1d-4d1d-8d1d-1d1d1d1d1d01"
CHANNEL_WEBHOOK = "1d1d1d1d-1d1d-4d1d-8d1d-1d1d1d1d1d02"
# A user holding a temporary password with a known literal value: the
# forced-change corpus restores a fixed hash for it, so both sides can drive the
# same old/new password pairs without reading the seed secret.
FORCED_ID = "1e1e1e1e-1e1e-4e1e-8e1e-1e1e1e1e1e01"
FORCED_USERNAME = "parity-s8-forced"
FORCED_PASSWORD = "Parity-S8-Start!42"

# S4 fixtures: searchable items with labels/components, a project workflow
# status and deterministic saved filters.
ITEM_BUG = "5b5b5b5b-5b5b-4b5b-8b5b-5b5b5b5b5b51"
SPRINT_ACTIVE = "1a1a1a1a-1a1a-4a1a-8a1a-1a1a1a1a1a01"
SPRINT_PLANNED = "1a1a1a1a-1a1a-4a1a-8a1a-1a1a1a1a1a02"
SPRINT_COMPLETED = "1a1a1a1a-1a1a-4a1a-8a1a-1a1a1a1a1a03"
SPRINT_LEGACY = "1a1a1a1a-1a1a-4a1a-8a1a-1a1a1a1a1a04"
SPRINT_EMPTY = "1a1a1a1a-1a1a-4a1a-8a1a-1a1a1a1a1a05"
SPRINT_OTHER = "1a1a1a1a-1a1a-4a1a-8a1a-1a1a1a1a1a06"
SPRINT_DONE_ITEM = "6b6b6b6b-6b6b-4b6b-8b6b-6b6b6b6b6b61"
SPRINT_ITEM_ONE = "1b1b1b1b-1b1b-4b1b-8b1b-1b1b1b1b1b61"
SPRINT_ITEM_TWO = "1b1b1b1b-1b1b-4b1b-8b1b-1b1b1b1b1b62"
SPRINT_ITEM_THREE = "1b1b1b1b-1b1b-4b1b-8b1b-1b1b1b1b1b63"
SPRINT_ITEM_DONE = "1b1b1b1b-1b1b-4b1b-8b1b-1b1b1b1b1b64"
ITEM_REQ2 = "5b5b5b5b-5b5b-4b5b-8b5b-5b5b5b5b5b52"
FILTER_PRIVATE = "6f6f6f6f-6f6f-4f6f-8f6f-6f6f6f6f6f61"
FILTER_SHARED = "6f6f6f6f-6f6f-4f6f-8f6f-6f6f6f6f6f62"
FILTER_OTHER = "6f6f6f6f-6f6f-4f6f-8f6f-6f6f6f6f6f63"

TS0 = datetime(2026, 1, 1, 0, 0, 0)
TS1 = datetime(2026, 1, 1, 0, 0, 1)
TS2 = datetime(2026, 1, 1, 0, 0, 2)
TS3 = datetime(2026, 1, 1, 0, 0, 3)
TS_EARLY = datetime(2025, 12, 1, 0, 0, 0)
TS_SEARCH = datetime(2026, 1, 2, 0, 0, 0)

USER_INSERT = (
    "INSERT INTO users (id, username, email, full_name, hashed_password, role, "
    "is_active, must_change_password, user_kind, auth_epoch, created_at, updated_at) "
    "VALUES (:id, :username, :email, :full_name, :password, :role, :is_active, "
    ":must_change, :user_kind, 0, :ts, :ts)"
)


async def insert_user(
    session, *, user_id: str, username: str, email: str, full_name: str,
    role: str = "developer", is_active: bool = True, user_kind: str = "human",
    must_change_password: bool = False, password: str | None = None,
) -> None:
    await session.execute(
        text(USER_INSERT),
        {
            "id": user_id,
            "username": username,
            "email": email,
            "full_name": full_name,
            "password": pwd_context.hash(password or PASSWORD),
            "role": role,
            "is_active": is_active,
            "user_kind": user_kind,
            "must_change": must_change_password,
            "ts": TS0,
        },
    )


async def insert_work_item(
    session, *, item_id: str, number: int, title: str, created: datetime,
    status: str, item_type: str = "requirement", project: str = PROJECT_ID,
    parent: str | None = None, story_points: float | None = None,
    remaining_estimate: float | None = None,
) -> None:
    await session.execute(
        text(
            "INSERT INTO work_items (id, title, description, type, status, revision, "
            "priority, project_id, number, rank, parent_id, reporter_id, completion_percentage, "
            "clarification_questions, story_points, remaining_estimate, created_at, updated_at) "
            "VALUES (:id, :title, NULL, :type, :status, 1, 'medium', :project, :number, "
            ":rank, :parent, :reporter, 0, '[]'::json, :points, :remaining, :created, :created)"
        ),
        {
            "id": item_id,
            "title": title,
            "type": item_type,
            "project": project,
            "number": number,
            "rank": str(number - 1),
            "parent": parent,
            "reporter": USER_ID,
            "created": created,
            "status": status,
            "points": story_points,
            "remaining": remaining_estimate,
        },
    )


async def main() -> int:
    async with async_session() as session:
        await session.execute(
            text("DELETE FROM notifications WHERE project_id IN (:a, :b, :c)"),
            {"a": PROJECT_ID, "b": PROJECT_TWO, "c": PROJECT_PERM},
        )
        await session.execute(
            text("DELETE FROM notification_channels WHERE project_id IN (:a, :b, :c)"),
            {"a": PROJECT_ID, "b": PROJECT_TWO, "c": PROJECT_PERM},
        )
        await session.execute(text("DELETE FROM sprint_snapshots"))
        await session.execute(text("DELETE FROM sprint_items"))
        await session.execute(text("DELETE FROM sprints"))
        await session.execute(
            text("DELETE FROM kanban_card_moves WHERE board_id = :board"), {"board": BOARD_ID}
        )
        await session.execute(text("DELETE FROM kanban_boards WHERE id = :board"), {"board": BOARD_ID})
        await session.execute(text("DELETE FROM role_permissions"))
        await session.execute(text("DELETE FROM audit_logs WHERE entity_type = 'work_item'"))
        await session.execute(text("DELETE FROM saved_filters"))
        await session.execute(text("DELETE FROM workflow_statuses"))
        await session.execute(
            text("DELETE FROM work_item_components WHERE component_id IN (SELECT id FROM components)")
        )
        await session.execute(text("DELETE FROM components"))
        await session.execute(text("DELETE FROM work_item_labels"))
        await session.execute(text("DELETE FROM labels"))
        await session.execute(text("DELETE FROM work_item_key_aliases"))
        await session.execute(
            text("DELETE FROM work_item_links WHERE source_id IN (SELECT id FROM work_items) OR target_id IN (SELECT id FROM work_items)")
        )
        await session.execute(
            text("DELETE FROM work_items WHERE project_id IN (:a, :b, :c)"),
            {"a": PROJECT_ID, "b": PROJECT_TWO, "c": PROJECT_PERM},
        )
        await session.execute(text("DELETE FROM project_teams"))
        await session.execute(text("DELETE FROM milestones"))
        await session.execute(
            text("DELETE FROM project_members WHERE project_id IN (:a, :b, :c)"),
            {"a": PROJECT_ID, "b": PROJECT_TWO, "c": PROJECT_PERM},
        )
        await session.execute(
            text("DELETE FROM projects WHERE id IN (:a, :b, :c)"),
            {"a": PROJECT_ID, "b": PROJECT_TWO, "c": PROJECT_PERM},
        )
        await session.execute(text("DELETE FROM teams"))
        await session.execute(text("DELETE FROM portfolios"))
        await session.execute(
            text("DELETE FROM users WHERE username = ANY(:names)"),
            {
                "names": [
                    USERNAME,
                    MEMBER_USERNAME,
                    OUTSIDER_USERNAME,
                    PERM_OWNER_USERNAME,
                    PERM_ADMIN_USERNAME,
                    PERM_MEMBER_USERNAME,
                    "parity-inactive",
                    "parity-agent",
                    FORCED_USERNAME,
                ]
            },
        )

        await insert_user(
            session,
            user_id=USER_ID,
            username=USERNAME,
            email="parity-admin@example.test",
            full_name="Parity Admin",
            role="admin",
        )
        await insert_user(
            session,
            user_id=MEMBER_ID,
            username=MEMBER_USERNAME,
            email="parity-viewer@example.test",
            full_name="Parity Viewer",
        )
        await insert_user(
            session,
            user_id=OUTSIDER_ID,
            username=OUTSIDER_USERNAME,
            email="parity-outsider@example.test",
            full_name="Parity Outsider",
        )
        await insert_user(
            session,
            user_id=INACTIVE_ID,
            username="parity-inactive",
            email="parity-inactive@example.test",
            full_name="Parity Inactive",
            is_active=False,
        )
        await insert_user(
            session,
            user_id=AGENT_ID,
            username="parity-agent",
            email="parity-agent@example.test",
            full_name="Parity Agent",
            user_kind="agent",
        )
        await insert_user(
            session,
            user_id=FORCED_ID,
            username=FORCED_USERNAME,
            email="parity-s8-forced@example.test",
            full_name="Parity S8 Forced",
            role="developer",
            must_change_password=True,
            password=FORCED_PASSWORD,
        )
        await insert_user(
            session,
            user_id=PERM_OWNER_ID,
            username=PERM_OWNER_USERNAME,
            email="parity-owner@example.test",
            full_name="Parity Owner",
        )
        await insert_user(
            session,
            user_id=PERM_ADMIN_ID,
            username=PERM_ADMIN_USERNAME,
            email="parity-project-admin@example.test",
            full_name="Parity Project Admin",
        )
        await insert_user(
            session,
            user_id=PERM_MEMBER_ID,
            username=PERM_MEMBER_USERNAME,
            email="parity-project-member@example.test",
            full_name="Parity Project Member",
        )

        await session.execute(
            text(
                "INSERT INTO portfolios (id, name, key, description, status, created_at, updated_at) "
                "VALUES (:one, 'Parity Portfolio', 'PFP', NULL, 'active', :ts, :ts), "
                "(:two, 'Parity Other Portfolio', 'PFQ', NULL, 'active', :ts, :ts)"
            ),
            {"one": PORTFOLIO_ID, "two": PORTFOLIO_OTHER, "ts": TS0},
        )
        await session.execute(
            text(
                "INSERT INTO teams (id, portfolio_id, name, key, description, status, created_at, updated_at) "
                "VALUES (:one, :portfolio, 'Parity Team', 'PTM', NULL, 'active', :ts, :ts), "
                "(:two, NULL, 'Parity Loose Team', 'PTL', NULL, 'active', :ts, :ts)"
            ),
            {"one": TEAM_ID, "two": TEAM_UNLINKED, "portfolio": PORTFOLIO_ID, "ts": TS0},
        )
        for project_id, name, key, owner, counter, portfolio in (
            (PROJECT_ID, "Parity Project", "PAR", USER_ID, 4, PORTFOLIO_ID),
            (PROJECT_TWO, "Parity Second Project", PROJECT_TWO_KEY, USER_ID, 1, None),
            (PROJECT_PERM, "Parity Perm Project", PROJECT_PERM_KEY, PERM_OWNER_ID, 2, None),
        ):
            await session.execute(
                text(
                    "INSERT INTO projects (id, name, key, description, status, owner_id, portfolio_id, "
                    "next_work_item_number, event_sequence, working_days, block_on_dependencies, "
                    "created_at, updated_at) VALUES (:id, :name, :key, NULL, 'active', :owner, :portfolio, "
                    ":counter, 0, '[0,1,2,3,4]'::json, false, :ts, :ts)"
                ),
                {
                    "id": project_id,
                    "name": name,
                    "key": key,
                    "owner": owner,
                    "portfolio": portfolio,
                    "counter": counter,
                    "ts": TS0,
                },
            )
        await session.execute(
            text(
                "INSERT INTO project_members (id, project_id, user_id, role, created_at, updated_at) "
                "VALUES (gen_random_uuid(), :project, :user, 'viewer', :ts, :ts)"
            ),
            {"project": PROJECT_ID, "user": MEMBER_ID, "ts": TS0},
        )
        for user_id, role in (
            (PERM_ADMIN_ID, "admin"),
            (PERM_MEMBER_ID, "member"),
            (MEMBER_ID, "viewer"),
        ):
            await session.execute(
                text(
                    "INSERT INTO project_members (id, project_id, user_id, role, created_at, updated_at) "
                    "VALUES (gen_random_uuid(), :project, :user, :role, :ts, :ts)"
                ),
                {"project": PROJECT_PERM, "user": user_id, "role": role, "ts": TS0},
            )
        await session.execute(
            text(
                "INSERT INTO project_teams (id, project_id, team_id, role, created_at, updated_at) "
                "VALUES (gen_random_uuid(), :project, :team, 'member', :ts, :ts)"
            ),
            {"project": PROJECT_ID, "team": TEAM_ID, "ts": TS0},
        )
        await session.execute(
            text(
                "INSERT INTO milestones (id, project_id, name, description, status, due_date, completed_at, "
                "created_at, updated_at) VALUES (:one, :project, 'Parity Milestone', NULL, 'open', NULL, NULL, :ts, :ts), "
                "(:two, :other, 'Parity Other Milestone', NULL, 'open', NULL, NULL, :ts, :ts)"
            ),
            {"one": MILESTONE_ID, "two": MILESTONE_OTHER, "project": PROJECT_ID, "other": PROJECT_TWO, "ts": TS0},
        )

        await session.execute(
            text(
                "INSERT INTO kanban_boards (id, project_id, name, description, board_type, is_active, "
                "show_cycle_time, show_lead_time, show_throughput, show_cfd, created_at, updated_at) "
                "VALUES (:id, :project, 'Parity Board', 'Parity board fixture', 'project', true, "
                "true, true, true, true, :ts, :ts)"
            ),
            {"id": BOARD_ID, "project": PROJECT_ID, "ts": TS0},
        )
        for column_id, name, status_key, statuses, wip, order, done in (
            (COL_TODO, "待处理", "needs_triage",
             '["needs_review","needs_triage","ready_for_planning"]', 1, 0, False),
            (COL_DOING, "进行中", "in_progress", '["in_progress"]', 5, 1, False),
            (COL_VALIDATE, "待验证", "needs_validation", '["needs_validation"]', 3, 2, False),
            (COL_DONE, "完成", "done", '["closed","done"]', None, 3, True),
        ):
            await session.execute(
                text(
                    "INSERT INTO kanban_columns (id, board_id, name, status_key, statuses, wip_limit, "
                    "color, sort_order, is_done_column, is_blocked_column, created_at, updated_at) "
                    "VALUES (:id, :board, :name, :status_key, CAST(:statuses AS json), :wip, NULL, :order, "
                    ":done, false, :ts, :ts)"
                ),
                {
                    "id": column_id, "board": BOARD_ID, "name": name, "status_key": status_key,
                    "statuses": statuses, "wip": wip, "order": order, "done": done, "ts": TS0,
                },
            )
        await session.execute(
            text(
                "INSERT INTO kanban_swimlanes (id, board_id, name, color, sort_order, filter_priority, "
                "filter_type, filter_assignee_id, created_at, updated_at) "
                "VALUES (:id, :board, 'Parity lane', NULL, 0, NULL, NULL, NULL, :ts, :ts)"
            ),
            {"id": LANE_ID, "board": BOARD_ID, "ts": TS0},
        )
        for move_id, item, from_column, to_column, moved in (
            (MOVE_ONE, ITEM_ONE, "needs_triage", "in_progress", TS_SEARCH),
            (MOVE_TWO, ITEM_ONE, "in_progress", "done", datetime(2026, 1, 4, 0, 0, 0)),
            (MOVE_THREE, ITEM_TWO, "needs_triage", "in_progress", datetime(2026, 1, 3, 0, 0, 0)),
            (MOVE_FOUR, ITEM_TWO, "in_progress", "done", datetime(2026, 1, 4, 0, 0, 0)),
        ):
            await session.execute(
                text(
                    "INSERT INTO kanban_card_moves (id, board_id, work_item_id, from_column, to_column, "
                    "moved_by_id, actor_type, created_at, updated_at) "
                    "VALUES (:id, :board, :item, :from_column, :to_column, :mover, 'human', :ts, :ts)"
                ),
                {
                    "id": move_id, "board": BOARD_ID, "item": item, "from_column": from_column,
                    "to_column": to_column, "mover": USER_ID, "ts": moved,
                },
            )
        await insert_work_item(
            session,
            item_id=PERM_ITEM,
            number=1,
            title="Parity perm item",
            created=TS_EARLY + timedelta(minutes=30),
            status="needs_triage",
            project=PROJECT_PERM,
        )
        for item_id, number, title, created, status in (
            (ITEM_ONE, 1, TITLE_ONE, TS1, "needs_triage"),
            (ITEM_TWO, 2, TITLE_TWO, TS2, "needs_triage"),
            (ITEM_THREE, 3, TITLE_THREE, TS3, "needs_validation"),
        ):
            await insert_work_item(
                session,
                item_id=item_id,
                number=number,
                title=title,
                created=created,
                status=status,
            )
        for offset, (item_id, number, title, item_type, parent) in enumerate((
            (PARENT_EPIC, 100, "Parity epic", "epic", None),
            (PARENT_STORY, 101, "Parity story", "story", PARENT_EPIC),
            (PARENT_SUBTASK, 102, "Parity subtask", "subtask", PARENT_STORY),
            (CHILD_ONE, 103, "Parity child", "subtask", ITEM_ONE),
        )):
            await insert_work_item(
                session,
                item_id=item_id,
                number=number,
                title=title,
                created=TS_EARLY + timedelta(minutes=offset),
                status="needs_triage",
                item_type=item_type,
                parent=parent,
            )
        await insert_work_item(
            session,
            item_id=EPIC_OTHER,
            number=200,
            title="Parity other epic",
            created=TS_EARLY + timedelta(minutes=10),
            status="needs_triage",
            item_type="epic",
            project=PROJECT_TWO,
        )

        for component_id, project_id, name, lead in (
            (COMPONENT_ONE, PROJECT_ID, "Parity Component", MEMBER_ID),
            (COMPONENT_TWO, PROJECT_ID, "Parity Component Two", None),
            (COMPONENT_OTHER, PROJECT_TWO, "Parity Foreign Component", None),
            (COMPONENT_DELETED, PROJECT_ID, "Parity Deletable Component", None),
        ):
            await session.execute(
                text(
                    "INSERT INTO components (id, project_id, name, description, lead_id, created_at, updated_at) "
                    "VALUES (:id, :project, :name, NULL, :lead, :ts, :ts)"
                ),
                {"id": component_id, "project": project_id, "name": name, "lead": lead, "ts": TS0},
            )
        await session.execute(
            text(
                "INSERT INTO workflow_statuses (id, project_id, key, name, category, position, "
                "is_system, is_active, created_at, updated_at) VALUES "
                "(gen_random_uuid(), :project, 'code_review', 'Code Review', 'in_progress', 3, "
                "false, true, :ts, :ts)"
            ),
            {"project": PROJECT_ID, "ts": TS0},
        )

        for offset, (item_id, number, title, item_type, status, kind, owner, points, due, labels) in enumerate((
            (ITEM_BUG, 300, "Parity login crash", "bug", "needs_triage", None, MEMBER_ID, 3.0,
             datetime(2026, 3, 1), ["backend", "Ops"]),
            (ITEM_REQ2, 301, "Parity 登录需求", "requirement", "code_review", "functional",
             None, 5.0, None, ["frontend"]),
        )):
            await session.execute(
                text(
                    "INSERT INTO work_items (id, title, description, type, status, revision, "
                    "priority, project_id, number, rank, parent_id, reporter_id, owner_id, "
                    "requirement_kind, story_points, due_date, completion_percentage, "
                    "clarification_questions, created_at, updated_at) VALUES (:id, :title, "
                    ":description, :type, :status, 1, 'medium', :project, :number, :rank, NULL, "
                    ":reporter, :owner, :kind, :points, :due, 0, '[]'::json, :created, :created)"
                ),
                {
                    "id": item_id,
                    "title": title,
                    "description": f"{title} 的说明文本",
                    "type": item_type,
                    "status": status,
                    "project": PROJECT_ID,
                    "number": number,
                    "rank": str(number - 1),
                    "reporter": USER_ID,
                    "owner": owner,
                    "kind": kind,
                    "points": points,
                    "due": due,
                    "created": TS_SEARCH + timedelta(minutes=offset),
                },
            )
            for name in labels:
                await session.execute(
                    text(
                        "INSERT INTO labels (id, project_id, name, name_lower, created_at, updated_at) "
                        "VALUES (gen_random_uuid(), :project, :name, :lower, :ts, :ts) "
                        "ON CONFLICT (project_id, name_lower) DO NOTHING"
                    ),
                    {"project": PROJECT_ID, "name": name, "lower": name.lower(), "ts": TS0},
                )
                await session.execute(
                    text(
                        "INSERT INTO work_item_labels (work_item_id, label_id) "
                        "SELECT CAST(:item AS uuid), id FROM labels WHERE project_id = :project "
                        "AND name_lower = :lower ON CONFLICT DO NOTHING"
                    ),
                    {"item": item_id, "project": PROJECT_ID, "lower": name.lower()},
                )
        await session.execute(
            text(
                "INSERT INTO work_item_components (id, work_item_id, component_id, created_at, updated_at) "
                "VALUES (gen_random_uuid(), :item, :component, :ts, :ts)"
            ),
            {"item": ITEM_BUG, "component": COMPONENT_ONE, "ts": TS0},
        )
        for filter_id, owner, name, project, shared, favorite, rql, conditions, sort, created in (
            (FILTER_PRIVATE, USER_ID, "Parity private filter", PROJECT_ID, False, True,
             "status = needs_triage", "[]", None, TS0),
            (FILTER_SHARED, USER_ID, "Parity shared filter", PROJECT_ID, True, False, None,
             '[{"field": "status", "operator": "eq", "value": "done"}]',
             '{"field": "created_at", "direction": "asc"}', TS1),
            (FILTER_OTHER, MEMBER_ID, "Parity other filter", None, False, False,
             "status = done", "[]", None, TS2),
        ):
            await session.execute(
                text(
                    "INSERT INTO saved_filters (id, name, owner_id, project_id, is_shared, favorite, "
                    "rql, conditions, sort, created_at, updated_at) VALUES (:id, :name, :owner, "
                    ":project, :shared, :favorite, :rql, :conditions, :sort, :created, :created)"
                ),
                {
                    "id": filter_id,
                    "name": name,
                    "owner": owner,
                    "project": project,
                    "shared": shared,
                    "favorite": favorite,
                    "rql": rql,
                    "conditions": conditions,
                    "sort": sort,
                    "created": created,
                },
            )
        # --- S7 sprint fixtures -------------------------------------------------
        await session.execute(
            text(
                "UPDATE work_items SET story_points = :points, remaining_estimate = :remaining "
                "WHERE id = :id"
            ),
            {"points": 6.0, "remaining": 4.0, "id": ITEM_ONE},
        )
        await session.execute(
            text(
                "UPDATE work_items SET story_points = :points, remaining_estimate = :remaining "
                "WHERE id = :id"
            ),
            {"points": 7.0, "remaining": 6.0, "id": ITEM_TWO},
        )
        await insert_work_item(
            session,
            item_id=SPRINT_DONE_ITEM,
            number=400,
            title="Parity sprint done item",
            created=TS3 + timedelta(minutes=5),
            status="done",
            story_points=2.0,
        )
        for sprint_id, name, status, start, end, project, created in (
            (SPRINT_ACTIVE, "Parity Sprint Active", "active",
             datetime(2026, 1, 1), datetime(2026, 1, 14), PROJECT_ID, TS0),
            (SPRINT_PLANNED, "Parity Sprint Planned", "planning",
             datetime(2026, 1, 15), datetime(2026, 1, 28), PROJECT_ID, TS1),
            (SPRINT_COMPLETED, "Parity Sprint Completed", "completed",
             datetime(2025, 12, 1), datetime(2025, 12, 14), PROJECT_ID, TS_EARLY),
            (SPRINT_LEGACY, "Parity Sprint Legacy", "completed",
             datetime(2025, 11, 1), datetime(2025, 11, 14), PROJECT_ID, TS_EARLY),
            (SPRINT_EMPTY, "Parity Sprint No Snapshot", "completed",
             datetime(2025, 10, 1), datetime(2025, 10, 14), PROJECT_ID, TS_EARLY),
            (SPRINT_OTHER, "Parity Other Sprint", "planning",
             datetime(2026, 1, 1), datetime(2026, 1, 14), PROJECT_TWO, TS0),
        ):
            await session.execute(
                text(
                    "INSERT INTO sprints (id, project_id, name, goal, status, start_date, "
                    "end_date, created_at, updated_at) VALUES (:id, :project, :name, NULL, "
                    ":status, :start, :end, :created, :created)"
                ),
                {
                    "id": sprint_id, "project": project, "name": name, "status": status,
                    "start": start.date(), "end": end.date(), "created": created,
                },
            )
        for membership_id, item_id, sprint_id, assignee in (
            (SPRINT_ITEM_ONE, ITEM_ONE, SPRINT_ACTIVE, MEMBER_ID),
            (SPRINT_ITEM_TWO, ITEM_TWO, SPRINT_ACTIVE, None),
            (SPRINT_ITEM_THREE, ITEM_THREE, SPRINT_ACTIVE, None),
            (SPRINT_ITEM_DONE, SPRINT_DONE_ITEM, SPRINT_ACTIVE, None),
        ):
            await session.execute(
                text(
                    "INSERT INTO sprint_items (id, sprint_id, work_item_id, assignee_id, "
                    "reviewer_id, created_at, updated_at) VALUES (:id, :sprint, "
                    ":item, :assignee, NULL, :ts, :ts)"
                ),
                {
                    "id": membership_id, "sprint": sprint_id, "item": item_id,
                    "assignee": assignee, "ts": TS0,
                },
            )

        points_by_item = {
            ITEM_ONE: 6.0,
            ITEM_TWO: 7.0,
            ITEM_THREE: None,
            SPRINT_DONE_ITEM: 2.0,
            ITEM_BUG: 3.0,
            ITEM_REQ2: 5.0,
        }
        remaining_by_item = {
            ITEM_ONE: 4.0,
            ITEM_TWO: 6.0,
            ITEM_THREE: 0.0,
            SPRINT_DONE_ITEM: 0.0,
            ITEM_BUG: 0.0,
            ITEM_REQ2: 0.0,
        }

        def snapshot_row(sprint_id, day, facts):
            detailed = facts is not None
            if detailed:
                completed = [fact for fact in facts if fact[1] == "done"]
                total_points = sum(
                    points_by_item[item] for item, _, in facts if points_by_item[item] is not None
                )
                completed_points = sum(
                    points_by_item[item] for item, _ in completed if points_by_item[item] is not None
                )
                remaining = sum(
                    remaining_by_item[item] for item, category in facts if category != "done"
                )
                snapshot_items = json.dumps(
                    [
                        {
                            "work_item_id": item,
                            "story_points": points_by_item[item],
                            "category": category,
                        }
                        for item, category in facts
                    ]
                )
                return {
                    "sprint": sprint_id, "day": day, "total": len(facts),
                    "completed": len(completed), "total_points": total_points,
                    "completed_points": completed_points, "remaining": remaining,
                    "items": snapshot_items,
                }
            return facts

        legacy_rows = {
            (SPRINT_COMPLETED, datetime(2025, 12, 2)): {
                "sprint": SPRINT_COMPLETED, "day": datetime(2025, 12, 2).date(), "total": 1,
                "completed": 1, "total_points": 5.0, "completed_points": 5.0,
                "remaining": 0.0, "items": None,
            },
            (SPRINT_LEGACY, datetime(2025, 11, 1)): {
                "sprint": SPRINT_LEGACY, "day": datetime(2025, 11, 1).date(), "total": 2,
                "completed": 1, "total_points": 8.0, "completed_points": 5.0,
                "remaining": 3.0, "items": None,
            },
        }
        snapshots = [
            snapshot_row(SPRINT_ACTIVE, datetime(2026, 1, 1), [
                (ITEM_ONE, "todo"), (ITEM_TWO, "todo"), (ITEM_THREE, "todo"),
            ]),
            snapshot_row(SPRINT_ACTIVE, datetime(2026, 1, 2), [
                (ITEM_ONE, "in_progress"), (ITEM_TWO, "todo"), (ITEM_THREE, "todo"),
            ]),
            snapshot_row(SPRINT_ACTIVE, datetime(2026, 1, 3), [
                (ITEM_ONE, "in_progress"), (ITEM_TWO, "todo"), (ITEM_BUG, "todo"),
            ]),
            snapshot_row(SPRINT_ACTIVE, datetime(2026, 1, 5), [
                (ITEM_ONE, "in_progress"), (ITEM_TWO, "done"), (ITEM_BUG, "todo"),
            ]),
            snapshot_row(SPRINT_COMPLETED, datetime(2025, 12, 1), [
                (ITEM_REQ2, "todo"),
            ]),
        ]
        for row in snapshots:
            row = dict(row)
            row["day"] = row["day"].date()
            await session.execute(
                text(
                    "INSERT INTO sprint_snapshots (id, sprint_id, snapshot_date, total_items, "
                    "completed_items, total_points, completed_points, remaining_hours, "
                    "snapshot_items, created_at, updated_at) VALUES (gen_random_uuid(), "
                    ":sprint, :day, :total, :completed, :total_points, :completed_points, "
                    ":remaining, CAST(:items AS json), :ts, :ts)"
                ),
                {**row, "ts": TS0},
            )
        for row in legacy_rows.values():
            await session.execute(
                text(
                    "INSERT INTO sprint_snapshots (id, sprint_id, snapshot_date, total_items, "
                    "completed_items, total_points, completed_points, remaining_hours, "
                    "snapshot_items, created_at, updated_at) VALUES (gen_random_uuid(), "
                    ":sprint, :day, :total, :completed, :total_points, :completed_points, "
                    ":remaining, NULL, :ts, :ts)"
                ),
                {**row, "ts": TS0},
            )

        # --- S8 notification fixtures -----------------------------------------
        await session.execute(
            text(
                "INSERT INTO notification_channels (id, project_id, name, channel_type, target, "
                "is_active, created_at, updated_at) VALUES "
                "(:in_app, :project, 'Parity In-App', 'in_app', NULL, true, :ts0, :ts0), "
                "(:webhook, :project, 'Parity Webhook', 'webhook', 'https://example.test/hook', "
                "true, :ts1, :ts1)"
            ),
            {
                "in_app": CHANNEL_IN_APP, "webhook": CHANNEL_WEBHOOK,
                "project": PROJECT_ID, "ts0": TS0, "ts1": TS1,
            },
        )
        for notification_id, recipient, title, created, read_at, related in (
            (NOTIF_MINE_UNREAD, MEMBER_ID, "Parity own unread", TS2, None, None),
            (NOTIF_MINE_READ, MEMBER_ID, "Parity own read", TS1, TS1, None),
            (NOTIF_OTHER, OUTSIDER_ID, "Parity other recipient", TS3, None, None),
            (NOTIF_BROADCAST, None, "Parity broadcast", TS0, None, ITEM_ONE),
        ):
            await session.execute(
                text(
                    "INSERT INTO notifications (id, project_id, channel_id, recipient_id, title, "
                    "message, status, provider_response, sent_at, mention_context, "
                    "related_entity_type, related_entity_id, read_at, created_at, updated_at) "
                    "VALUES (:id, :project, NULL, :recipient, :title, :message, 'sent', "
                    "'seeded fixture', :ts, NULL, :related_type, :related, :read_at, :ts, :ts)"
                ),
                {
                    "id": notification_id, "project": PROJECT_ID, "recipient": recipient,
                    "title": title, "message": f"{title} 的通知正文", "ts": created,
                    "related_type": "work_item" if related else None, "related": related,
                    "read_at": read_at,
                },
            )

        await session.commit()
    print(
        f"seeded {USERNAME}, {MEMBER_USERNAME}, {OUTSIDER_USERNAME}, "
        f"{PERM_OWNER_USERNAME}, {PERM_ADMIN_USERNAME}, {PERM_MEMBER_USERNAME}, "
        f"3 projects, 8 work items, 4 components"
    )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
