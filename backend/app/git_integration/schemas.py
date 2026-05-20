"""Git integration Pydantic schemas."""

from pydantic import BaseModel


class CommitInfo(BaseModel):
    commit_sha: str
    message: str
    author: str
    branch: str


class PushPayload(BaseModel):
    """Minimal push event payload for GitHub/GitLab webhooks."""
    ref: str | None = None
    before: str | None = None
    after: str | None = None
    repository: dict | None = None
    commits: list[dict] | None = None
    object_kind: str | None = None


class PullRequestPayload(BaseModel):
    """Minimal pull request event payload."""
    action: str | None = None
    number: int | None = None
    pull_request: dict | None = None
    object_kind: str | None = None
    merge_request: dict | None = None
    repository: dict | None = None
