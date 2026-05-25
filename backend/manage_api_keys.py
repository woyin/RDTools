"""Manage MCP API keys from the command line."""

from __future__ import annotations

import argparse
import asyncio
import json
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session
from app.models.api_key import ApiKey
from mcp_server.auth import generate_api_key, hash_api_key


async def create_key(
    db: AsyncSession, name: str, user_id: uuid.UUID | str, scopes: list[str]
) -> tuple[str, ApiKey]:
    """Create and persist an API key, returning the raw key once."""
    raw_key, _generated_hash, prefix = generate_api_key()
    api_key = ApiKey(
        name=name,
        key_hash=hash_api_key(raw_key),
        key_prefix=prefix,
        user_id=uuid.UUID(str(user_id)),
        scope_projects="[]",
        scope_entities=json.dumps(scopes),
    )
    db.add(api_key)
    await db.flush()
    await db.refresh(api_key)
    return raw_key, api_key


async def list_keys(db: AsyncSession) -> list[ApiKey]:
    """Return API keys in creation order."""
    result = await db.execute(select(ApiKey).order_by(ApiKey.created_at, ApiKey.name))
    return list(result.scalars().all())


async def revoke_key(db: AsyncSession, key_id: uuid.UUID | str) -> bool:
    """Deactivate an API key by id."""
    api_key = await db.get(ApiKey, uuid.UUID(str(key_id)))
    if api_key is None:
        return False
    api_key.is_active = False
    await db.flush()
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage RDTools MCP API keys")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create", help="Create a new API key")
    create.add_argument("--name", required=True, help="Display name for the key")
    create.add_argument("--user-id", required=True, help="User UUID that owns the key")
    create.add_argument(
        "--scope",
        action="append",
        default=[],
        dest="scopes",
        help="Scope to grant; can be passed multiple times",
    )

    subparsers.add_parser("list", help="List API keys")

    revoke = subparsers.add_parser("revoke", help="Revoke an API key")
    revoke.add_argument("key_id", help="API key UUID to revoke")
    return parser


async def _run_command(args: argparse.Namespace) -> int:
    async with async_session() as db:
        if args.command == "create":
            raw_key, api_key = await create_key(
                db, args.name, args.user_id, args.scopes
            )
            await db.commit()
            print(f"Created API key {api_key.id} ({api_key.key_prefix})")
            print(raw_key)
            return 0

        if args.command == "list":
            keys = await list_keys(db)
            for key in keys:
                status = "active" if key.is_active else "revoked"
                print(f"{key.id}\t{key.name}\t{key.key_prefix}\t{status}")
            return 0

        if args.command == "revoke":
            revoked = await revoke_key(db, args.key_id)
            await db.commit()
            if revoked:
                print(f"Revoked API key {args.key_id}")
                return 0
            print(f"API key not found: {args.key_id}")
            return 1

    return 1


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return asyncio.run(_run_command(args))


if __name__ == "__main__":
    raise SystemExit(main())
