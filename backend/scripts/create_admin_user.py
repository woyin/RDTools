"""Create or promote a user from the command line (bootstrap for production)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session
from app.core.password_policy import validate_password
from app.core.security import get_password_hash
from app.models.user import User, UserRole


async def create_user(
    db: AsyncSession,
    username: str,
    email: str,
    password: str,
    full_name: str | None,
    role: str,
) -> User:
    result = await db.execute(
        select(User).where((User.username == username) | (User.email == email))
    )
    if result.scalar_one_or_none() is not None:
        raise SystemExit(f"用户名或邮箱已存在: {username} / {email}")

    is_valid, errors = validate_password(password)
    if not is_valid:
        raise SystemExit("密码不符合策略：" + "；".join(errors))

    hashed = get_password_hash(password)
    user = User(
        username=username,
        email=email,
        hashed_password=hashed,
        full_name=full_name,
        role=role,
        password_history=json.dumps([hashed]),
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return user


async def promote_admin(db: AsyncSession, username: str) -> User:
    result = await db.execute(select(User).where(User.username == username))
    user = result.scalar_one_or_none()
    if user is None:
        raise SystemExit(f"用户不存在: {username}")
    user.role = UserRole.admin.value
    await db.flush()
    await db.refresh(user)
    return user


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Bootstrap an RDTools user")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create", help="Create a new user")
    create.add_argument("--username", required=True)
    create.add_argument("--email", required=True)
    create.add_argument("--password", required=True)
    create.add_argument("--full-name", default=None)
    create.add_argument(
        "--role",
        default=UserRole.developer.value,
        choices=[role.value for role in UserRole],
    )

    promote = subparsers.add_parser("promote", help="Promote a user to admin")
    promote.add_argument("--username", required=True)
    return parser


async def main() -> None:
    args = build_parser().parse_args()
    async with async_session() as db:
        if args.command == "create":
            user = await create_user(
                db, args.username, args.email, args.password, args.full_name, args.role
            )
        else:
            user = await promote_admin(db, args.username)
        await db.commit()
    print(f"OK user={user.username} role={user.role} id={user.id}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
