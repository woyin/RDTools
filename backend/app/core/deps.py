"""Common dependencies for route handlers."""

import uuid
from collections.abc import AsyncIterator

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.execution_context import (
    ExecutionContext,
    reset_execution_context,
    set_execution_context,
)
from app.core.security import TokenData, verify_token
from app.models.user import User

security_scheme = HTTPBearer(auto_error=False)

_PASSWORD_ENDPOINTS = {"/api/v1/auth/me", "/api/v1/auth/password"}


def _password_change_allowed(path: str) -> bool:
    return path in _PASSWORD_ENDPOINTS


def _verify_credentials(token: str) -> tuple[uuid.UUID, TokenData]:
    """Decode and validate a bearer token; returns (user_id, token_data)."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="无法验证凭据",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        token_data = verify_token(token)
    except JWTError:
        raise credentials_exception
    if token_data.sub is None:
        raise credentials_exception
    try:
        user_id = uuid.UUID(token_data.sub)
    except ValueError:
        raise credentials_exception
    return user_id, token_data


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security_scheme),
    db: AsyncSession = Depends(get_db),
) -> AsyncIterator[User]:
    # Bearer header preferred; fall back to ?token= query param so SSE
    # endpoints (EventSource cannot set headers) can authenticate.
    token = credentials.credentials if credentials else request.query_params.get("token")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无法验证凭据",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user_id, token_data = _verify_credentials(token)

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    # auth_epoch is bumped on password/MFA changes, invalidating older tokens.
    if user is None or token_data.ver != user.auth_epoch:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无法验证凭据",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="用户已被禁用"
        )
    # Force-password users may only reach the profile and password endpoints.
    if user.must_change_password and not _password_change_allowed(request.url.path):
        raise HTTPException(status_code=403, detail="必须先修改临时密码")

    # Publish the execution identity for governance code (audit, scoping);
    # HTTP requests have no API-key scopes, so the context is unrestricted.
    context_token = set_execution_context(
        ExecutionContext.from_authentication(user, entrypoint="http")
    )
    try:
        yield user
    finally:
        reset_execution_context(context_token)
