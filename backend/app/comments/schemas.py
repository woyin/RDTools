"""Comment Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class CommentCreate(BaseModel):
    content: str
    parent_id: uuid.UUID | None = None


class CommentUpdate(BaseModel):
    """JR-U02: comment content editing (author only)."""

    content: str


class CommentResponse(BaseModel):
    id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    author_id: uuid.UUID
    content: str
    parent_id: uuid.UUID | None = None
    created_at: datetime
    author_name: str | None = None

    model_config = ConfigDict(from_attributes=True)
