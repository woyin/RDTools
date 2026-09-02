"""OAuth helper functions for token exchange and user matching."""

from __future__ import annotations

import uuid

import httpx
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.core.outbound_http import validate_outbound_url
from app.models.user import User, UserKind


async def exchange_code_for_token(
    code: str,
    redirect_uri: str,
    token_url: str,
    client_id: str,
    client_secret: str,
) -> str:
    """Exchange an OAuth authorization code for an access token."""
    await validate_outbound_url(token_url)
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
        response = await client.post(
            token_url,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
            },
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        token_data = response.json()
        return token_data["access_token"]


async def fetch_user_profile(token: str, profile_url: str) -> dict:
    """Fetch user profile from the OAuth provider using the access token."""
    await validate_outbound_url(profile_url)
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
        response = await client.get(
            profile_url,
            headers={"Authorization": f"Bearer {token}"},
        )
        response.raise_for_status()
        return response.json()


async def match_or_create_user(
    db: AsyncSession,
    email: str,
    username: str,
    provider: str,
) -> User:
    """Match an existing user by email, or create a new one."""
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if user is not None:
        if user.user_kind == UserKind.agent.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Agent 身份不能通过 OAuth 登录",
            )
        return user

    # Generate unique username if taken. Fetch all colliding suffixes in one
    # query instead of probing one username per round-trip.
    base_username = username
    taken = {
        row[0]
        for row in (
            await db.execute(
                select(User.username).where(User.username.startswith(base_username))
            )
        ).all()
    }
    counter = 1
    while username in taken:
        username = f"{base_username}_{counter}"
        counter += 1

    user = User(
        username=username,
        email=email,
        full_name=username,
        external_id=f"{provider}:{uuid.uuid4().hex[:12]}",
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return user


def generate_jwt_for_user(user: User) -> str:
    """Create a JWT access token for the given user."""
    return create_access_token(data={"sub": str(user.id), "ver": user.auth_epoch})
