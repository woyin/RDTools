"""IM integration Pydantic schemas."""

from pydantic import BaseModel


class IMNotification(BaseModel):
    title: str
    message: str
    url: str | None = None
    mentions: list[str] | None = None


class IMCommand(BaseModel):
    command: str
    description: str = ""
    work_item_number: str | None = None
