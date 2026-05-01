"""Portfolio API schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.portfolio import PortfolioStatus


class PortfolioCreate(BaseModel):
    name: str
    key: str
    description: str | None = None
    status: PortfolioStatus = PortfolioStatus.active


class PortfolioUpdate(BaseModel):
    name: str | None = None
    key: str | None = None
    description: str | None = None
    status: PortfolioStatus | None = None


class PortfolioResponse(BaseModel):
    id: uuid.UUID
    name: str
    key: str
    description: str | None = None
    status: PortfolioStatus
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
