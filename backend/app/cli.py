"""Minimal administration CLI for production bootstrap."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import or_, select

from app.core.database import async_session
from app.core.password_policy import validate_password
from app.core.security import get_password_hash
from app.models.user import User, UserRole


async def create_admin(username: str, email: str) -> int:
    password = getpass.getpass("Admin password: ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        print("Passwords do not match", file=sys.stderr)
        return 2
    valid, errors = validate_password(password)
    if not valid:
        print("; ".join(errors), file=sys.stderr)
        return 2

    async with async_session() as db:
        existing = await db.scalar(
            select(User).where(or_(User.username == username, User.email == email))
        )
        if existing:
            print("Username or email already exists", file=sys.stderr)
            return 1
        db.add(User(
            username=username,
            email=email,
            full_name=username,
            hashed_password=get_password_hash(password),
            role=UserRole.admin.value,
            must_change_password=False,
        ))
        await db.commit()
        print(f"Created administrator: {username}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    subcommands = parser.add_subparsers(dest="command", required=True)
    create = subcommands.add_parser("create-admin", help="Create a system administrator")
    create.add_argument("--username", required=True)
    create.add_argument("--email", required=True)
    args = parser.parse_args()
    return asyncio.run(create_admin(args.username, args.email))


if __name__ == "__main__":
    raise SystemExit(main())
