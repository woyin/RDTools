"""Git operations service — wraps subprocess calls to git."""

import asyncio
from pathlib import Path

from app.core.observability.logging import get_logger

logger = get_logger("app.git.service")

REPO_CACHE_DIR = Path("./repo_cache")


class GitService:
    @staticmethod
    async def _run_git(args: list[str], cwd: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            error_msg = stderr.decode()
            logger.warning("Git command failed: git %s — %s", " ".join(args), error_msg)
            raise RuntimeError(error_msg)
        return stdout.decode()

    @staticmethod
    async def ensure_cloned(repo_url: str, repo_id: str) -> Path:
        repo_dir = REPO_CACHE_DIR / repo_id
        if repo_dir.exists():
            logger.debug("Fetching updates for cached repo %s", repo_id)
            await GitService._run_git(["fetch", "--all"], str(repo_dir))
        else:
            REPO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            await GitService._run_git(
                ["clone", "--bare", repo_url, str(repo_dir)], cwd="."
            )
        return repo_dir

    @staticmethod
    async def list_commits(
        repo_dir: Path,
        ref: str = "HEAD",
        limit: int = 20,
        path: str | None = None,
    ) -> list[dict]:
        args = ["log", f"--max-count={limit}", "--format=%H|%s|%an|%aI", ref]
        if path:
            args += ["--", path]
        output = await GitService._run_git(args, str(repo_dir))
        commits: list[dict] = []
        for line in output.strip().split("\n"):
            if not line:
                continue
            parts = line.split("|", 3)
            commits.append(
                {
                    "sha": parts[0],
                    "message": parts[1],
                    "author": parts[2],
                    "date": parts[3],
                }
            )
        return commits

    @staticmethod
    async def list_tree(
        repo_dir: Path, ref: str = "HEAD", path: str = ""
    ) -> list[dict]:
        tree_ref = f"{ref}:{path}" if path else ref
        output = await GitService._run_git(["ls-tree", tree_ref], str(repo_dir))
        items: list[dict] = []
        for line in output.strip().split("\n"):
            if not line:
                continue
            parts = line.split(None, 3)
            mode, obj_type, sha, name = parts
            items.append(
                {
                    "name": name,
                    "path": f"{path}/{name}".lstrip("/") if path else name,
                    "type": obj_type,
                }
            )
        return sorted(items, key=lambda x: (x["type"] != "tree", x["name"]))

    @staticmethod
    async def get_file_content(repo_dir: Path, ref: str, path: str) -> str:
        return await GitService._run_git(["show", f"{ref}:{path}"], str(repo_dir))
