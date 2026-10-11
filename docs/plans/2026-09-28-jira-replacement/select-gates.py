"""Derive verify-all.sh gate selection from the changed file list.

Reads changed paths (one per line) on stdin; writes two lines to stdout:
  1. comma-separated gate list, or NONE when no gate matches
  2. "ALL" or a space-separated playwright spec list (relative to frontend/)
"""

import re
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
files = [line.strip() for line in sys.stdin if line.strip()]

ALL = "BE,BE-COV,COMPILE,TYPE,LINT,EVAL,MIG,PG,API,FE-LINT,FE-TEST,FE-TYPE,FE-BUILD,E2E"

def under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")

GATE_TOOLS = tuple(
    f"docs/plans/2026-09-28-jira-replacement/{name}"
    for name in ("verify-all.sh", "gate-cache.py", "select-gates.py")
)
BACKEND_DIRECTORIES = ("app", "scripts", "evals", "tests", "alembic")
BACKEND_CONFIG = ("backend/pyproject.toml", "backend/uv.lock", "backend/alembic.ini")
FRONTEND_DEPENDENCIES = ("frontend/package.json", "frontend/package-lock.json")
FRONTEND_CONFIG_PREFIXES = (
    "frontend/vite.config", "frontend/vitest.config", "frontend/tsconfig",
    "frontend/eslint.config", "frontend/playwright.config",
)


def known_input(path: str) -> bool:
    """Only known inputs may use a reduced gate set; new tools fail closed."""
    if path.startswith("docs/"):
        return True
    if path in BACKEND_CONFIG or any(
        under(path, f"backend/{directory}") for directory in BACKEND_DIRECTORIES
    ):
        return True
    return (
        any(under(path, f"frontend/{directory}") for directory in ("src", "public", "e2e"))
        or path == "frontend/index.html"
        or path in FRONTEND_DEPENDENCIES
        or path.startswith(FRONTEND_CONFIG_PREFIXES)
    )


# Backend dependency changes can affect SQL behavior, migrations, API types and
# browser bootstrapping as well as unit tests. Unknown product/config paths must
# not silently turn into NONE merely because they live under backend/frontend.
if any(not known_input(f) or f in GATE_TOOLS or f in BACKEND_CONFIG for f in files):
    print(ALL)
    print("ALL")
    sys.exit(0)

gates: list[str] = []

be_any = any(
    under(f, "backend/app") or under(f, "backend/scripts") or under(f, "backend/evals")
    or under(f, "backend/tests") or under(f, "backend/alembic")
    or f in ("backend/pyproject.toml", "backend/uv.lock", "backend/alembic.ini")
    for f in files
)
if be_any:
    gates += ["BE", "BE-COV", "COMPILE", "TYPE", "LINT", "EVAL"]
if any(under(f, "backend/app") for f in files):
    gates.append("API")  # the OpenAPI schema lives under backend/app
if any(f in FRONTEND_DEPENDENCIES for f in files):
    gates.append("API")  # dependencies also run the OpenAPI type generator

mig_pg = any(
    under(f, "backend/alembic") or under(f, "backend/app/models")
    or f == "backend/app/models.py" or under(f, "backend/tests/postgres")
    for f in files
)
if mig_pg:
    gates += ["MIG", "PG"]

fe_any = any(
    under(f, "frontend")
    for f in files
)
if fe_any:
    gates += ["FE-LINT", "FE-TEST", "FE-TYPE", "FE-BUILD"]

run_e2e = any(
    under(f, "frontend/e2e") or f == "frontend/playwright.config.ts"
    or f == "backend/scripts/e2e_bootstrap.py" or be_any or fe_any
    for f in files
)
if run_e2e:
    gates.append("E2E")

# --- E2E spec subset: only meaningful for backend-surface changes. Wide
# changes (frontend sources, e2e infra, app core/models/main, bare app
# modules like database.py) run every spec.
specs = "ALL"
backend_app_files = [f for f in files if under(f, "backend/app")]
frontend_or_e2e_changed = any(
    fe_any or under(f, "frontend/e2e") or f == "frontend/playwright.config.ts"
    or f == "backend/scripts/e2e_bootstrap.py"
    for f in files
)
wide_backend = any(
    f == "backend/app/main.py" or under(f, "backend/app/core")
    or under(f, "backend/app/models") or f == "backend/app/models.py"
    or len(Path(f).parts) == 3  # bare backend/app/<file>.py module
    for f in backend_app_files
)
if run_e2e and not frontend_or_e2e_changed and backend_app_files and not wide_backend:
    modules = {Path(f).parts[2] for f in backend_app_files}
    changed_prefixes: set[str] = set()
    for router in (root / "backend" / "app").rglob("*.py"):
        rel = router.relative_to(root).as_posix()
        parts = rel.split("/")
        in_changed_module = len(parts) >= 4 and parts[2] in modules
        if rel not in files and not in_changed_module:
            continue
        for match in re.finditer(r'APIRouter\(\s*prefix="([^"]+)"', router.read_text(errors="ignore")):
            changed_prefixes.add(match.group(1))
    if changed_prefixes:
        selected = []
        for spec in sorted((root / "frontend" / "e2e").glob("*.spec.ts")):
            text = spec.read_text(errors="ignore")
            hits = [p for p in changed_prefixes if f"api/v1{p}" in text]
            # Specs that reference no known API segment touch an unmapped
            # surface (shared flows): keep them in the subset.
            if hits or not re.search(r"api/v1/", text):
                selected.append(spec.relative_to(root / "frontend").as_posix())
        if selected:
            specs = " ".join(selected)

print(",".join(dict.fromkeys(gates)) if gates else "NONE")
print(specs)
