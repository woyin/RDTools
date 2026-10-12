"""Teams router: project members and user listing."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.project import Project
from app.models.team import ProjectMember, Team, TeamMember
from app.models.user import User, UserRole
from app.teams.schemas import (
    MemberAdd,
    MemberResponse,
    MemberUpdate,
    TeamCreate,
    TeamMemberAdd,
    TeamMemberResponse,
    TeamMemberUpdate,
    TeamResponse,
    TeamUpdate,
    UserListResponse,
)

router = APIRouter(prefix="/teams", tags=["teams"])

def _to_member_response(member: ProjectMember) -> MemberResponse:
    return MemberResponse(
        id=member.id,
        project_id=member.project_id,
        user_id=member.user_id,
        role=member.role,
        created_at=member.created_at,
        username=member.user.username if member.user else None,
        full_name=member.user.full_name if member.user else None,
        email=member.user.email if member.user else None,
        user_kind=member.user.user_kind if member.user else "human",
    )

def _to_team_member_response(member: TeamMember) -> TeamMemberResponse:
    return TeamMemberResponse(
        id=member.id,
        team_id=member.team_id,
        user_id=member.user_id,
        role=member.role,
        created_at=member.created_at,
        username=member.user.username if member.user else None,
        full_name=member.user.full_name if member.user else None,
    )

@router.get("/", response_model=list[TeamResponse])
async def list_teams(
    portfolio_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(Team)
    if portfolio_id:
        query = query.where(Team.portfolio_id == portfolio_id)
    result = await db.execute(query.order_by(Team.created_at.desc()))
    return result.scalars().all()

@router.post("/", response_model=TeamResponse, status_code=status.HTTP_201_CREATED)
async def create_team(
    data: TeamCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in (UserRole.admin.value, UserRole.manager.value):
        raise HTTPException(status_code=403, detail="仅管理员或经理可创建团队")

    existing = await db.execute(select(Team).where(Team.key == data.key))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="团队标识已存在")

    team = Team(**data.model_dump())
    db.add(team)
    await db.flush()
    await db.refresh(team)
    return team

@router.get(
    "/projects/{project_id}/members", response_model=list[MemberResponse]
)
async def list_members(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(ProjectMember).where(ProjectMember.project_id == project_id)
    )
    return [_to_member_response(m) for m in result.scalars().all()]

@router.post(
    "/projects/{project_id}/members",
    response_model=MemberResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_member(
    project_id: uuid.UUID,
    data: MemberAdd,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.administer
    )
    existing = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == data.user_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="该用户已是项目成员")

    member = ProjectMember(
        project_id=project_id,
        user_id=data.user_id,
        role=data.role.value,
    )
    db.add(member)
    await db.flush()
    await db.refresh(member)
    return _to_member_response(member)

@router.put(
    "/projects/{project_id}/members/{user_id}",
    response_model=MemberResponse,
)
async def update_member_role(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    data: MemberUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.administer
    )
    result = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if not member:
        raise HTTPException(status_code=404, detail="成员不存在")

    member.role = data.role.value
    await db.flush()
    await db.refresh(member)
    return _to_member_response(member)

@router.delete(
    "/projects/{project_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_member(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.administer
    )
    result = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if not member:
        raise HTTPException(status_code=404, detail="成员不存在")
    await db.delete(member)
    await db.flush()

@router.get("/users", response_model=list[UserListResponse])
async def list_users(
    project_id: uuid.UUID = Query(..., description="按项目过滤可见用户"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """列出项目成员（仅返回同项目用户，防止全量泄露）。"""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(User)
        .join(ProjectMember, ProjectMember.user_id == User.id)
        .where(ProjectMember.project_id == project_id, User.is_active.is_(True))
    )
    members = list(result.scalars().all())
    # Always include the project owner
    proj = await db.execute(
        select(Project).where(Project.id == project_id)
    )
    project = proj.scalar_one_or_none()
    if project and project.owner_id:
        owner_ids = {m.id for m in members}
        if project.owner_id not in owner_ids:
            owner_result = await db.execute(
                select(User).where(User.id == project.owner_id, User.is_active.is_(True))
            )
            owner = owner_result.scalar_one_or_none()
            if owner:
                members.append(owner)
    return members

@router.get("/users/available", response_model=list[UserListResponse])
async def list_available_users(
    project_id: uuid.UUID = Query(..., description="排除该项目现有成员的候选用户"),
    q: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """列出可加入项目的候选用户（已排除现有成员，仅限可添加成员者查询）。"""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.administer
    )
    project = await db.scalar(select(Project).where(Project.id == project_id))
    member_ids = select(ProjectMember.user_id).where(
        ProjectMember.project_id == project_id
    )
    stmt = select(User).where(
        User.is_active.is_(True),
        User.id.not_in(member_ids),
    )
    # The owner is always part of the project even without a member row.
    if project is not None and project.owner_id:
        stmt = stmt.where(User.id != project.owner_id)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                User.username.ilike(pattern),
                User.email.ilike(pattern),
                User.full_name.ilike(pattern),
            )
        )
    result = await db.execute(
        stmt.order_by(User.username.asc()).offset(offset).limit(limit)
    )
    return list(result.scalars().all())

@router.get("/{team_id}", response_model=TeamResponse)
async def get_team(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Team).where(Team.id == team_id))
    team = result.scalar_one_or_none()
    if not team:
        raise HTTPException(status_code=404, detail="团队不存在")
    return team

@router.put("/{team_id}", response_model=TeamResponse)
async def update_team(
    team_id: uuid.UUID,
    data: TeamUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in (UserRole.admin.value, UserRole.manager.value):
        raise HTTPException(status_code=403, detail="仅管理员或经理可更新团队")

    result = await db.execute(select(Team).where(Team.id == team_id))
    team = result.scalar_one_or_none()
    if not team:
        raise HTTPException(status_code=404, detail="团队不存在")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(team, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(team)
    return team

@router.get("/{team_id}/members", response_model=list[TeamMemberResponse])
async def list_team_members(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(TeamMember).where(TeamMember.team_id == team_id))
    return [_to_team_member_response(member) for member in result.scalars().all()]

@router.post("/{team_id}/members", response_model=TeamMemberResponse, status_code=status.HTTP_201_CREATED)
async def add_team_member(
    team_id: uuid.UUID,
    data: TeamMemberAdd,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in (UserRole.admin.value, UserRole.manager.value):
        raise HTTPException(status_code=403, detail="仅管理员或经理可管理团队成员")

    existing = await db.execute(
        select(TeamMember).where(
            TeamMember.team_id == team_id,
            TeamMember.user_id == data.user_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="该用户已是团队成员")
    member = TeamMember(team_id=team_id, user_id=data.user_id, role=data.role.value)
    db.add(member)
    await db.flush()
    await db.refresh(member)
    return _to_team_member_response(member)

@router.put("/{team_id}/members/{user_id}", response_model=TeamMemberResponse)
async def update_team_member(
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    data: TeamMemberUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in (UserRole.admin.value, UserRole.manager.value):
        raise HTTPException(status_code=403, detail="仅管理员或经理可管理团队成员")

    result = await db.execute(
        select(TeamMember).where(
            TeamMember.team_id == team_id,
            TeamMember.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if not member:
        raise HTTPException(status_code=404, detail="团队成员不存在")
    member.role = data.role.value
    await db.flush()
    await db.refresh(member)
    return _to_team_member_response(member)

@router.delete("/{team_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_team_member(
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in (UserRole.admin.value, UserRole.manager.value):
        raise HTTPException(status_code=403, detail="仅管理员或经理可管理团队成员")

    result = await db.execute(
        select(TeamMember).where(
            TeamMember.team_id == team_id,
            TeamMember.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if not member:
        raise HTTPException(status_code=404, detail="团队成员不存在")
    await db.delete(member)
    await db.flush()
