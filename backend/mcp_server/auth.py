"""Dual-mode authentication middleware for MCP server.

Supports API Key (rdtools_sk_...) and JWT token authentication.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.execution_context import MalformedScopeError, parse_scope_list
from app.core.security import verify_token
from app.models.api_key import ApiKey
from app.models.user import User

API_KEY_PREFIX = "rdtools_sk_"


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


def generate_api_key() -> tuple[str, str, str]:
    raw = API_KEY_PREFIX + secrets.token_urlsafe(32)
    hashed = hash_api_key(raw)
    prefix = raw[: len(API_KEY_PREFIX) + 8]
    return raw, hashed, prefix


async def authenticate_request(
    db: AsyncSession, token: str
) -> tuple[User | None, dict | None]:
    if token.startswith(API_KEY_PREFIX):
        return await _auth_api_key(db, token)
    return await _auth_jwt(db, token)


async def _auth_api_key(
    db: AsyncSession, token: str
) -> tuple[User | None, dict | None]:
    key_hash = hash_api_key(token)
    stmt = (
        select(User, ApiKey)
        .join(ApiKey, ApiKey.user_id == User.id)
        .where(ApiKey.key_hash == key_hash, ApiKey.is_active.is_(True), User.is_active.is_(True))
    )
    result = await db.execute(stmt)
    row = result.one_or_none()
    if row is None:
        return None, None
    user, api_key = row
    if api_key.expires_at and api_key.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        return None, None
    api_key.last_used_at = datetime.now(UTC)
    await db.flush()
    try:
        scopes = {
            "projects": list(parse_scope_list(api_key.scope_projects)),
            "entities": list(parse_scope_list(api_key.scope_entities)),
            "api_key_id": str(api_key.id),
        }
    except MalformedScopeError:
        # A key with malformed scope storage must not authenticate: unparseable
        # scopes would otherwise silently widen to unrestricted.
        return None, None
    return user, scopes


async def _auth_jwt(
    db: AsyncSession, token: str
) -> tuple[User | None, None]:
    try:
        token_data = verify_token(token)
    except Exception:
        return None, None
    if token_data.sub is None:
        return None, None
    try:
        user_id = uuid.UUID(token_data.sub)
    except ValueError:
        return None, None
    stmt = select(User).where(User.id == user_id, User.is_active.is_(True))
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    if user is not None and token_data.ver != user.auth_epoch:
        return None, None
    return user, None
