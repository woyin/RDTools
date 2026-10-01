"""Activity Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ActivityResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    action: str
    entity_type: str
    entity_id: uuid.UUID
    entity_title: str
    details: str | None = None
    created_at: datetime
    user_name: str | None = None

    model_config = ConfigDict(from_attributes=True)
