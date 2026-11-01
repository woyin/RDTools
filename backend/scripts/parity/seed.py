#!/usr/bin/env python3
"""Insert the deterministic fixture rows the parity corpus expects."""
from __future__ import annotations

import asyncio
import os
import sys

from sqlalchemy import delete, select

from app.core.security import pwd_context
from app.models.user import User, UserRole
from app.core.database import async_session

USERNAME = "parity-admin"
PASSWORD = "ParityPass123!"


async def main() -> int:
    async with async_session() as session:
        existing = await session.scalar(select(User).where(User.username == USERNAME))
        if existing is not None:
            await session.execute(delete(User).where(User.username == USERNAME))
            await session.commit()
        session.add(
            User(
                username=USERNAME,
                email="parity-admin@example.test",
                full_name="Parity Admin",
                hashed_password=pwd_context.hash(PASSWORD),
                role=UserRole.admin.value,
                is_active=True,
                must_change_password=False,
            )
        )
        await session.commit()
    print(f"seeded {USERNAME}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
