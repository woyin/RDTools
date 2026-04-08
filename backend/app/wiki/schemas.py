"""Wiki Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


# ---------------------------------------------------------------------------
# WikiSpace
# ---------------------------------------------------------------------------

class WikiSpaceCreate(BaseModel):
    name: str
    description: str | None = None
    icon: str | None = None
    project_id: uuid.UUID


class WikiSpaceUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    icon: str | None = None


class WikiSpaceResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str | None = None
    icon: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# WikiPage
# ---------------------------------------------------------------------------

class WikiPageCreate(BaseModel):
    space_id: uuid.UUID
    parent_id: uuid.UUID | None = None
    title: str
    content: str | None = None


class WikiPageUpdate(BaseModel):
    title: str | None = None
    content: str | None = None
    parent_id: uuid.UUID | None = None
    sort_order: int | None = None
    edit_summary: str | None = None


class WikiPageResponse(BaseModel):
    id: uuid.UUID
    space_id: uuid.UUID
    parent_id: uuid.UUID | None = None
    title: str
    content: str | None = None
    author_id: uuid.UUID
    sort_order: int
    is_archived: bool
    created_at: datetime
    updated_at: datetime
    author_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


class WikiPageTreeResponse(WikiPageResponse):
    children: list["WikiPageTreeResponse"] = []


# ---------------------------------------------------------------------------
# WikiPageVersion
# ---------------------------------------------------------------------------

class WikiPageVersionResponse(BaseModel):
    id: uuid.UUID
    page_id: uuid.UUID
    content: str
    version_number: int
    edited_by: uuid.UUID
    edit_summary: str | None = None
    created_at: datetime
    editor_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# WikiComment
# ---------------------------------------------------------------------------

class WikiCommentCreate(BaseModel):
    content: str
    parent_id: uuid.UUID | None = None


class WikiCommentResponse(BaseModel):
    id: uuid.UUID
    page_id: uuid.UUID
    author_id: uuid.UUID
    content: str
    parent_id: uuid.UUID | None = None
    created_at: datetime
    author_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

class WikiSearchResult(BaseModel):
    page_id: uuid.UUID
    title: str
    space_name: str
    snippet: str
    updated_at: datetime
