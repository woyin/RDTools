"""CI/CD integration Pydantic schemas."""

from pydantic import BaseModel


class BuildStatusEvent(BaseModel):
    repo: str = ""
    branch: str = ""
    status: str = ""
    commit: str = ""
    build_url: str = ""
    duration: float | None = None
