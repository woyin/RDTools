"""Watch and Vote Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class WatchCreate(BaseModel):
    entity_type: str
    entity_id: uuid.UUID


class WatchResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    created_at: datetime
    user_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


class VoteCreate(BaseModel):
    entity_type: str
    entity_id: uuid.UUID


class VoteResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    created_at: datetime
    user_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


class VoteSummaryResponse(BaseModel):
    entity_type: str
    entity_id: uuid.UUID
    vote_count: int
    voted_by_me: bool
