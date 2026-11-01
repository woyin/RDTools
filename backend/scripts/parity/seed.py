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
TITLE_ONE = "Parity alpha"
TITLE_TWO = "Parity beta"
USERNAME = "parity-admin"
PASSWORD = "ParityPass123!"
TS0 = datetime(2026, 1, 1, 0, 0, 0)
TS1 = datetime(2026, 1, 1, 0, 0, 1)
TS2 = datetime(2026, 1, 1, 0, 0, 2)


async def main() -> int:
    async with async_session() as session:
        await session.execute(text("DELETE FROM work_item_labels WHERE work_item_id IN (:a, :b)"), {"a": ITEM_ONE, "b": ITEM_TWO})
        await session.execute(text("DELETE FROM work_items WHERE id IN (:a, :b)"), {"a": ITEM_ONE, "b": ITEM_TWO})
        await session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": PROJECT_ID})
        await session.execute(text("DELETE FROM users WHERE username = :name"), {"name": USERNAME})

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
                ":owner, 3, 0, '[0,1,2,3,4]'::json, false, :ts, :ts)"
            ),
            {"id": PROJECT_ID, "owner": USER_ID, "ts": TS0},
        )
        for item_id, number, title, created in (
            (ITEM_ONE, 1, TITLE_ONE, TS1),
            (ITEM_TWO, 2, TITLE_TWO, TS2),
        ):
            await session.execute(
                text(
                    "INSERT INTO work_items (id, title, description, type, status, revision, "
                    "priority, project_id, number, rank, reporter_id, completion_percentage, "
                    "clarification_questions, created_at, updated_at) VALUES (:id, :title, NULL, "
                    "'requirement', 'needs_triage', 1, 'medium', :project, :number, :rank, :reporter, "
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
                },
            )
        await session.commit()
    print(f"seeded {USERNAME}, 1 project, 2 work items")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
