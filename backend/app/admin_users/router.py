"""Administrator-only user lifecycle API."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin_users.schemas import AdminPasswordReset, AdminUserCreate, AdminUserUpdate
from app.audit_logs.service import AuditService
from app.auth.schemas import UserResponse
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.password_policy import validate_password
from app.core.security import get_password_hash
from app.models.user import User, UserRole

router = APIRouter(prefix="/admin/users", tags=["系统用户管理"])


def _ensure_admin(user: User) -> None:
    if user.role != UserRole.admin.value:
        raise HTTPException(status_code=403, detail="仅系统管理员可管理用户")


async def _get_user(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    return user


async def _ensure_not_last_admin(db: AsyncSession, user: User) -> None:
    if user.role != UserRole.admin.value or not user.is_active:
        return
    count = await db.scalar(
        select(func.count(User.id)).where(
            User.role == UserRole.admin.value,
            User.is_active.is_(True),
            User.id != user.id,
        )
    )
    if not count:
        raise HTTPException(status_code=409, detail="不能禁用或降级最后一个管理员")


@router.get("/", response_model=list[UserResponse])
async def list_users(
    include_inactive: bool = False,
    q: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _ensure_admin(current_user)
    stmt = select(User)
    if not include_inactive:
        stmt = stmt.where(User.is_active.is_(True))
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.username.ilike(pattern), User.email.ilike(pattern)))
    result = await db.execute(
        stmt.order_by(User.created_at.desc(), User.id.desc()).offset(offset).limit(limit)
    )
    return result.scalars().all()


@router.post("/", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    data: AdminUserCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _ensure_admin(current_user)
    existing = await db.scalar(
        select(User).where(or_(User.username == data.username, User.email == data.email))
    )
    if existing:
        raise HTTPException(status_code=409, detail="用户名或邮箱已存在")
    valid, errors = validate_password(data.password)
    if not valid:
        raise HTTPException(status_code=422, detail="；".join(errors))
    hashed = get_password_hash(data.password)
    user = User(
        username=data.username,
        email=data.email,
        full_name=data.full_name,
        role=data.role.value,
        hashed_password=hashed,
        password_history=json.dumps([hashed]),
        must_change_password=data.must_change_password,
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    await AuditService.log_action(
        db, user_id=current_user.id, action="create_user",
        entity_type="user", entity_id=str(user.id),
        changes={"role": user.role, "must_change_password": user.must_change_password},
    )
    return user


@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: uuid.UUID,
    data: AdminUserUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _ensure_admin(current_user)
    user = await _get_user(db, user_id)
    update = data.model_dump(exclude_unset=True)
    deactivating = update.get("is_active") is False
    demoting = "role" in update and update["role"] != UserRole.admin
    if user.id == current_user.id and (deactivating or demoting):
        raise HTTPException(status_code=409, detail="不能禁用或降级当前管理员账户")
    if deactivating or demoting:
        await _ensure_not_last_admin(db, user)
    before = {field: getattr(user, field) for field in update}
    for field, value in update.items():
        setattr(user, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(user)
    await AuditService.log_action(
        db, user_id=current_user.id, action="update_user",
        entity_type="user", entity_id=str(user.id),
        changes={field: {"old": before[field], "new": getattr(user, field)} for field in update},
    )
    return user


@router.post("/{user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    user_id: uuid.UUID,
    data: AdminPasswordReset,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _ensure_admin(current_user)
    user = await _get_user(db, user_id)
    valid, errors = validate_password(data.new_password)
    if not valid:
        raise HTTPException(status_code=422, detail="；".join(errors))
    hashed = get_password_hash(data.new_password)
    user.hashed_password = hashed
    user.password_history = json.dumps([hashed])
    user.must_change_password = True
    user.auth_epoch += 1
    user.mfa_enabled = False
    user.mfa_secret = None
    await db.flush()
    await AuditService.log_action(
        db, user_id=current_user.id, action="reset_user_password",
        entity_type="user", entity_id=str(user.id),
        changes={"sessions_revoked": True, "mfa_disabled": True},
    )
