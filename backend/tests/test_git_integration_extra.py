"""Extra coverage for app.git router and service.

All git subprocess invocations are stubbed via monkeypatching — no real
processes are spawned and no network access happens.
"""

import asyncio
import uuid
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

import app.git.service as git_service_module
from app.git.service import GitService
from app.models.repository import Repository

GIT_API = "/api/v1/repos"


# ---------------------------------------------------------------------------
# Fakes / helpers
# ---------------------------------------------------------------------------


class FakeProc:
    """Stand-in for asyncio.subprocess.Process."""

    def __init__(self, stdout: bytes = b"", stderr: bytes = b"", returncode: int = 0):
        self._stdout = stdout
        self._stderr = stderr
        self.returncode = returncode

    async def communicate(self):
        return self._stdout, self._stderr


def _patch_subprocess(monkeypatch, procs):
    calls = []

    async def fake_create_subprocess_exec(*args, **kwargs):
        calls.append({"args": args, "kwargs": kwargs})
        return procs.pop(0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)
    return calls


def _patch_run_git(monkeypatch, outputs):
    """Replace GitService._run_git with a recorder returning canned outputs."""
    calls = []

    async def fake_run_git(args, cwd):
        calls.append({"args": list(args), "cwd": cwd})
        return outputs.pop(0)

    monkeypatch.setattr(GitService, "_run_git", fake_run_git)
    return calls


async def _no_validate(url):
    return None


@pytest_asyncio.fixture
async def client(app_client):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest_asyncio.fixture
async def repo_row(db_session, seed_project):
    repo = Repository(
        project_id=seed_project.id,
        name="demo",
        url="https://example.com/demo.git",
        default_branch="main",
    )
    db_session.add(repo)
    await db_session.flush()
    await db_session.refresh(repo)
    return repo


# ---------------------------------------------------------------------------
# GitService._run_git
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_git_returns_stdout(monkeypatch):
    calls = _patch_subprocess(monkeypatch, [FakeProc(b"hello\n")])
    out = await GitService._run_git(["status", "--short"], "/srv/repo")
    assert out == "hello\n"
    assert calls[0]["args"][0] == "git"
    assert calls[0]["args"][1] == "status"
    assert calls[0]["kwargs"]["cwd"] == "/srv/repo"


@pytest.mark.asyncio
async def test_run_git_failure_raises_runtime_error(monkeypatch):
    _patch_subprocess(monkeypatch, [FakeProc(b"", b"fatal: not a repo\n", returncode=128)])
    with pytest.raises(RuntimeError, match="fatal: not a repo"):
        await GitService._run_git(["log"], "/srv/repo")


# ---------------------------------------------------------------------------
# GitService.ensure_cloned
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ensure_cloned_clones_when_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(git_service_module, "validate_outbound_url", _no_validate)
    monkeypatch.setattr(git_service_module, "REPO_CACHE_DIR", tmp_path)
    calls = _patch_run_git(monkeypatch, [""])

    result = await GitService.ensure_cloned("https://example.com/demo.git", "repo-1")

    assert result == tmp_path / "repo-1"
    assert calls[0]["args"][0] == "clone"
    assert calls[0]["args"][1] == "--bare"
    assert calls[0]["args"][2] == "https://example.com/demo.git"


@pytest.mark.asyncio
async def test_ensure_cloned_fetches_when_cached(monkeypatch, tmp_path):
    monkeypatch.setattr(git_service_module, "validate_outbound_url", _no_validate)
    monkeypatch.setattr(git_service_module, "REPO_CACHE_DIR", tmp_path)
    (tmp_path / "repo-2").mkdir()
    calls = _patch_run_git(monkeypatch, [""])

    result = await GitService.ensure_cloned("https://example.com/demo.git", "repo-2")

    assert result == tmp_path / "repo-2"
    assert calls[0]["args"] == ["fetch", "--all"]
    assert calls[0]["cwd"] == str(tmp_path / "repo-2")


# ---------------------------------------------------------------------------
# GitService.list_commits / list_tree / get_file_content
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_commits_parses_output(monkeypatch):
    output = "aaa|feat: login|alice|2024-01-01\n\nbbb|fix: crash|bob|2024-01-02\n"
    calls = _patch_run_git(monkeypatch, [output])

    commits = await GitService.list_commits(Path("/repo"), "main", limit=5, path="src")

    assert commits == [
        {"sha": "aaa", "message": "feat: login", "author": "alice", "date": "2024-01-01"},
        {"sha": "bbb", "message": "fix: crash", "author": "bob", "date": "2024-01-02"},
    ]
    args = calls[0]["args"]
    assert "--max-count=5" in args
    assert args[-2:] == ["--", "src"]


@pytest.mark.asyncio
async def test_list_commits_without_path(monkeypatch):
    _patch_run_git(monkeypatch, ["abc|msg|dev|2024-02-02\n"])
    commits = await GitService.list_commits(Path("/repo"))
    assert commits[0]["sha"] == "abc"


@pytest.mark.asyncio
async def test_list_tree_sorts_dirs_first(monkeypatch):
    output = "100644 blob 222\tREADME.md\n040000 tree 111\tsrc\n"
    calls = _patch_run_git(monkeypatch, [output])

    items = await GitService.list_tree(Path("/repo"), "main", "src")

    assert items == [
        {"name": "src", "path": "src/src", "type": "tree"},
        {"name": "README.md", "path": "src/README.md", "type": "blob"},
    ]
    assert calls[0]["args"] == ["ls-tree", "main:src"]


@pytest.mark.asyncio
async def test_list_tree_empty_output(monkeypatch):
    _patch_run_git(monkeypatch, ["\n"])
    items = await GitService.list_tree(Path("/repo"), "main", "")
    assert items == []


@pytest.mark.asyncio
async def test_get_file_content_success(monkeypatch):
    calls = _patch_run_git(monkeypatch, ["12\n", "hello world!"])
    content = await GitService.get_file_content(Path("/repo"), "main", "a.py")
    assert content == "hello world!"
    assert calls[0]["args"] == ["cat-file", "-s", "main:a.py"]
    assert calls[1]["args"] == ["show", "main:a.py"]


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_path", ["", "a\x00b", "x" * 2001])
async def test_get_file_content_rejects_invalid_path(monkeypatch, bad_path):
    calls = _patch_run_git(monkeypatch, [])
    with pytest.raises(RuntimeError, match="无效的文件路径"):
        await GitService.get_file_content(Path("/repo"), "main", bad_path)
    assert calls == []


@pytest.mark.asyncio
async def test_get_file_content_size_not_int(monkeypatch):
    _patch_run_git(monkeypatch, ["not-a-number\n"])
    with pytest.raises(RuntimeError, match="无法确定文件大小"):
        await GitService.get_file_content(Path("/repo"), "main", "a.py")


@pytest.mark.asyncio
async def test_get_file_content_too_large(monkeypatch):
    _patch_run_git(monkeypatch, [f"{1024 * 1024 + 1}\n"])
    with pytest.raises(RuntimeError, match="文件超过在线查看限制"):
        await GitService.get_file_content(Path("/repo"), "main", "big.bin")


@pytest.mark.parametrize(
    "bad_ref", ["", "-" + "evil", "r" * 256, "bad\x00ref"]
)
def test_validate_ref_rejects_bad_refs(bad_ref):
    with pytest.raises(RuntimeError, match="无效的 Git ref"):
        GitService._validate_ref(bad_ref)


# ---------------------------------------------------------------------------
# Router: repository update / delete extras
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_repository_not_found(client):
    res = await client.put(f"{GIT_API}/{uuid.uuid4()}", json={"name": "x"})
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_update_repository_rejects_bad_url(client, repo_row):
    res = await client.put(f"{GIT_API}/{repo_row.id}", json={"url": "http://insecure.example.com/r.git"})
    assert res.status_code == 400


@pytest.mark.asyncio
async def test_update_repository_valid_url(client, repo_row):
    res = await client.put(
        f"{GIT_API}/{repo_row.id}",
        json={"url": "https://example.com/new.git", "default_branch": "develop"},
    )
    assert res.status_code == 200
    assert res.json()["url"] == "https://example.com/new.git"
    assert res.json()["default_branch"] == "develop"


@pytest.mark.asyncio
async def test_delete_repository_not_found(client):
    res = await client.delete(f"{GIT_API}/{uuid.uuid4()}")
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_create_repository_rejects_non_https_url(client, seed_project):
    res = await client.post(
        f"{GIT_API}/",
        json={
            "project_id": str(seed_project.id),
            "name": "bad",
            "url": "http://example.com/repo.git",
        },
    )
    assert res.status_code == 400

    res = await client.post(
        f"{GIT_API}/",
        json={
            "project_id": str(seed_project.id),
            "name": "bad",
            "url": "https://user:pass@example.com/repo.git",
        },
    )
    assert res.status_code == 400


# ---------------------------------------------------------------------------
# Router: commits / tree / blob endpoints (service fully stubbed)
# ---------------------------------------------------------------------------


def _stub_service(monkeypatch, *, clone_exc=None, commits=None, commits_exc=None,
                  tree=None, tree_exc=None, blob=None, blob_exc=None):
    """Stub GitService methods in the router's namespace."""
    recorded = {}

    async def fake_ensure_cloned(repo_url, repo_id):
        recorded["clone"] = (repo_url, repo_id)
        if clone_exc:
            raise clone_exc
        return Path("/tmp/fake-repo-dir")

    async def fake_list_commits(repo_dir, ref, limit, path):
        recorded["commits"] = (repo_dir, ref, limit, path)
        if commits_exc:
            raise commits_exc
        return commits

    async def fake_list_tree(repo_dir, ref, path):
        recorded["tree"] = (repo_dir, ref, path)
        if tree_exc:
            raise tree_exc
        return tree

    async def fake_get_file_content(repo_dir, ref, path):
        recorded["blob"] = (repo_dir, ref, path)
        if blob_exc:
            raise blob_exc
        return blob

    monkeypatch.setattr(GitService, "ensure_cloned", fake_ensure_cloned)
    monkeypatch.setattr(GitService, "list_commits", fake_list_commits)
    monkeypatch.setattr(GitService, "list_tree", fake_list_tree)
    monkeypatch.setattr(GitService, "get_file_content", fake_get_file_content)
    return recorded


@pytest.mark.asyncio
async def test_list_commits_endpoint_happy(client, repo_row, monkeypatch):
    recorded = _stub_service(
        monkeypatch,
        commits=[{"sha": "aaa", "message": "m", "author": "a", "date": "2024-01-01"}],
    )
    res = await client.get(f"{GIT_API}/{repo_row.id}/commits", params={"limit": 5})
    assert res.status_code == 200
    assert res.json()[0]["sha"] == "aaa"
    # default ref falls back to repo.default_branch
    assert recorded["commits"][1] == "main"
    assert recorded["commits"][2] == 5


@pytest.mark.asyncio
async def test_list_commits_endpoint_explicit_ref_and_path(client, repo_row, monkeypatch):
    recorded = _stub_service(monkeypatch, commits=[])
    res = await client.get(
        f"{GIT_API}/{repo_row.id}/commits",
        params={"ref": "dev", "path": "src", "limit": 3},
    )
    assert res.status_code == 200
    assert res.json() == []
    assert recorded["commits"][1] == "dev"
    assert recorded["commits"][3] == "src"


@pytest.mark.asyncio
async def test_list_commits_endpoint_repo_not_found(client, monkeypatch):
    _stub_service(monkeypatch)
    res = await client.get(f"{GIT_API}/{uuid.uuid4()}/commits")
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_list_commits_endpoint_clone_failure(client, repo_row, monkeypatch):
    _stub_service(monkeypatch, clone_exc=RuntimeError("clone failed"))
    res = await client.get(f"{GIT_API}/{repo_row.id}/commits")
    assert res.status_code == 500
    assert "Git 操作失败" in res.json()["detail"]


@pytest.mark.asyncio
async def test_list_commits_endpoint_service_failure(client, repo_row, monkeypatch):
    _stub_service(monkeypatch, commits_exc=RuntimeError("bad ref"))
    res = await client.get(f"{GIT_API}/{repo_row.id}/commits")
    assert res.status_code == 500
    assert "bad ref" in res.json()["detail"]


@pytest.mark.asyncio
async def test_list_tree_endpoint_happy(client, repo_row, monkeypatch):
    recorded = _stub_service(
        monkeypatch,
        tree=[{"name": "src", "path": "src", "type": "tree"}],
    )
    res = await client.get(f"{GIT_API}/{repo_row.id}/tree", params={"path": ""})
    assert res.status_code == 200
    assert res.json()[0]["name"] == "src"
    assert recorded["tree"][1] == "main"


@pytest.mark.asyncio
async def test_list_tree_endpoint_repo_not_found(client, monkeypatch):
    _stub_service(monkeypatch)
    res = await client.get(f"{GIT_API}/{uuid.uuid4()}/tree")
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_list_tree_endpoint_service_failure(client, repo_row, monkeypatch):
    _stub_service(monkeypatch, tree_exc=RuntimeError("no tree"))
    res = await client.get(f"{GIT_API}/{repo_row.id}/tree", params={"ref": "dev"})
    assert res.status_code == 500
    assert "no tree" in res.json()["detail"]


@pytest.mark.asyncio
async def test_get_blob_endpoint_happy(client, repo_row, monkeypatch):
    recorded = _stub_service(monkeypatch, blob="print('hi')")
    res = await client.get(f"{GIT_API}/{repo_row.id}/blob", params={"path": "a.py"})
    assert res.status_code == 200
    assert res.json() == {"content": "print('hi')", "path": "a.py"}
    assert recorded["blob"][2] == "a.py"


@pytest.mark.asyncio
async def test_get_blob_endpoint_explicit_ref(client, repo_row, monkeypatch):
    recorded = _stub_service(monkeypatch, blob="x")
    res = await client.get(
        f"{GIT_API}/{repo_row.id}/blob", params={"path": "a.py", "ref": "v1"}
    )
    assert res.status_code == 200
    assert recorded["blob"][1] == "v1"


@pytest.mark.asyncio
async def test_get_blob_endpoint_repo_not_found(client, monkeypatch):
    _stub_service(monkeypatch)
    res = await client.get(f"{GIT_API}/{uuid.uuid4()}/blob", params={"path": "a.py"})
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_get_blob_endpoint_service_failure(client, repo_row, monkeypatch):
    _stub_service(monkeypatch, blob_exc=RuntimeError("blob too large"))
    res = await client.get(f"{GIT_API}/{repo_row.id}/blob", params={"path": "a.py"})
    assert res.status_code == 500
    assert "blob too large" in res.json()["detail"]
