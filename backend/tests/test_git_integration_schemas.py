"""Tests for git integration webhook payload schemas."""

from app.git_integration.schemas import CommitInfo, PullRequestPayload, PushPayload


def test_commit_info_schema():
    info = CommitInfo(
        commit_sha="abc123", message="fix: thing", author="dev", branch="main"
    )
    assert info.commit_sha == "abc123"


def test_push_payload_defaults():
    payload = PushPayload()
    assert payload.ref is None
    assert payload.commits is None

    full = PushPayload(
        ref="refs/heads/main",
        before="0" * 40,
        after="1" * 40,
        repository={"name": "repo"},
        commits=[{"id": "abc"}],
        object_kind="push",
    )
    assert full.repository["name"] == "repo"


def test_pull_request_payload_defaults():
    payload = PullRequestPayload()
    assert payload.action is None
    assert payload.merge_request is None

    gh = PullRequestPayload(action="opened", number=7, pull_request={"title": "t"})
    assert gh.number == 7

    gl = PullRequestPayload(object_kind="merge_request", merge_request={"iid": 3})
    assert gl.merge_request["iid"] == 3
