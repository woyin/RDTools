"""Git / repository Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class RepositoryCreate(BaseModel):
    project_id: uuid.UUID
    name: str
    url: str
    description: str | None = None
    default_branch: str = "main"


class RepositoryUpdate(BaseModel):
    name: str | None = None
    url: str | None = None
    description: str | None = None
    default_branch: str | None = None


class RepositoryResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    url: str
    description: str | None = None
    default_branch: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CommitInfo(BaseModel):
    sha: str
    message: str
    author: str
    date: str


class FileTreeItem(BaseModel):
    name: str
    path: str
    type: str  # "file" or "dir"
    size: int | None = None
