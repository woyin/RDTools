#!/usr/bin/env python3
"""Insert the deterministic fixture rows the parity corpus expects.

Timestamps and identifiers are fixed so both servers return byte-identical
payloads for read-only cases.
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime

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
TS0 = datetime(2026, 1, 1, 0, 0, 0)
TS1 = datetime(2026, 1, 1, 0, 0, 1)
TS2 = datetime(2026, 1, 1, 0, 0, 2)
TS3 = datetime(2026, 1, 1, 0, 0, 3)


async def main() -> int:
    async with async_session() as session:
        await session.execute(text("DELETE FROM audit_logs WHERE entity_id IN (:a, :b, :c)"), {"a": ITEM_ONE, "b": ITEM_TWO, "c": ITEM_THREE})
        await session.execute(text("DELETE FROM work_item_labels WHERE work_item_id IN (:a, :b, :c)"), {"a": ITEM_ONE, "b": ITEM_TWO, "c": ITEM_THREE})
        await session.execute(text("DELETE FROM work_item_links WHERE source_id IN (:a, :b, :c) OR target_id IN (:a, :b, :c)"), {"a": ITEM_ONE, "b": ITEM_TWO, "c": ITEM_THREE})
        await session.execute(text("DELETE FROM work_items WHERE id IN (:a, :b, :c)"), {"a": ITEM_ONE, "b": ITEM_TWO, "c": ITEM_THREE})
        await session.execute(text("DELETE FROM project_members WHERE project_id = :id"), {"id": PROJECT_ID})
        await session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": PROJECT_ID})
        await session.execute(text("DELETE FROM users WHERE username = ANY(:names)"), {"names": [USERNAME, MEMBER_USERNAME, OUTSIDER_USERNAME]})

        await session.execute(
            text(
                "INSERT INTO users (id, username, email, full_name, hashed_password, role, "
                "is_active, must_change_password, user_kind, auth_epoch, created_at, updated_at) "
                "VALUES (:id, :username, :email, :full_name, :password, 'admin', true, false, "
                "'human', 0, :ts, :ts)"
            ),
            {
                "id": USER_ID,
                "username": USERNAME,
                "email": "parity-admin@example.test",
                "full_name": "Parity Admin",
                "password": pwd_context.hash(PASSWORD),
                "ts": TS0,
            },
        )
        await session.execute(
            text(
                "INSERT INTO projects (id, name, key, description, status, owner_id, "
                "next_work_item_number, event_sequence, working_days, block_on_dependencies, "
                "created_at, updated_at) VALUES (:id, 'Parity Project', 'PAR', NULL, 'active', "
                ":owner, 4, 0, '[0,1,2,3,4]'::json, false, :ts, :ts)"
            ),
            {"id": PROJECT_ID, "owner": USER_ID, "ts": TS0},
        )
        for user_id, username, email, full_name in (
            (MEMBER_ID, MEMBER_USERNAME, "parity-viewer@example.test", "Parity Viewer"),
            (OUTSIDER_ID, OUTSIDER_USERNAME, "parity-outsider@example.test", "Parity Outsider"),
        ):
            await session.execute(
                text(
                    "INSERT INTO users (id, username, email, full_name, hashed_password, role, "
                    "is_active, must_change_password, user_kind, auth_epoch, created_at, updated_at) "
                    "VALUES (:id, :username, :email, :full_name, :password, 'user', true, false, "
                    "'human', 0, :ts, :ts)"
                ),
                {
                    "id": user_id,
                    "username": username,
                    "email": email,
                    "full_name": full_name,
                    "password": pwd_context.hash(PASSWORD),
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
        for item_id, number, title, created, status in (
            (ITEM_ONE, 1, TITLE_ONE, TS1, "needs_triage"),
            (ITEM_TWO, 2, TITLE_TWO, TS2, "needs_triage"),
            (ITEM_THREE, 3, TITLE_THREE, TS3, "needs_validation"),
        ):
            await session.execute(
                text(
                    "INSERT INTO work_items (id, title, description, type, status, revision, "
                    "priority, project_id, number, rank, reporter_id, completion_percentage, "
                    "clarification_questions, created_at, updated_at) VALUES (:id, :title, NULL, "
                    "'requirement', :status, 1, 'medium', :project, :number, :rank, :reporter, "
                    "0, '[]'::json, :created, :created)"
                ),
                {
                    "id": item_id,
                    "title": title,
                    "project": PROJECT_ID,
                    "number": number,
                    "rank": str(number - 1),
                    "reporter": USER_ID,
                    "created": created,
                    "status": status,
                },
            )
        await session.commit()
    print(f"seeded {USERNAME}, {MEMBER_USERNAME}, {OUTSIDER_USERNAME}, 1 project, 3 work items")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
