"""Portfolio router for product lines and customers."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.portfolio import Portfolio
from app.models.user import User, UserRole
from app.portfolios.schemas import PortfolioCreate, PortfolioResponse, PortfolioUpdate

router = APIRouter(prefix="/portfolios", tags=["产品线/客户"])


def _require_admin_or_manager(user: User) -> None:
    if user.role not in (UserRole.admin.value, UserRole.manager.value):
        raise HTTPException(status_code=403, detail="仅管理员或经理可执行此操作")


@router.get("/", response_model=list[PortfolioResponse])
async def list_portfolios(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Portfolio).order_by(Portfolio.created_at.desc()))
    return result.scalars().all()

@router.post("/", response_model=PortfolioResponse, status_code=status.HTTP_201_CREATED)
async def create_portfolio(
    data: PortfolioCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_admin_or_manager(current_user)
    existing = await db.execute(select(Portfolio).where(Portfolio.key == data.key))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="产品线/客户标识已存在")
    portfolio = Portfolio(**data.model_dump())
    db.add(portfolio)
    await db.flush()
    await db.refresh(portfolio)
    return portfolio

@router.get("/{portfolio_id}", response_model=PortfolioResponse)
async def get_portfolio(
    portfolio_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Portfolio).where(Portfolio.id == portfolio_id))
    portfolio = result.scalar_one_or_none()
    if not portfolio:
        raise HTTPException(status_code=404, detail="产品线/客户不存在")
    return portfolio

@router.put("/{portfolio_id}", response_model=PortfolioResponse)
async def update_portfolio(
    portfolio_id: uuid.UUID,
    data: PortfolioUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_admin_or_manager(current_user)
    result = await db.execute(select(Portfolio).where(Portfolio.id == portfolio_id))
    portfolio = result.scalar_one_or_none()
    if not portfolio:
        raise HTTPException(status_code=404, detail="产品线/客户不存在")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(portfolio, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(portfolio)
    return portfolio
