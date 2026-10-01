# RDTools backend

The RDTools backend is an asynchronous FastAPI application using SQLAlchemy and Alembic. SQLite is the default local database; PostgreSQL is used in production.

## Development

Python 3.14 and [uv](https://docs.astral.sh/uv/) are required.

```bash
uv sync --extra dev
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

Set `RDTOOLS_DATABASE__URL` to use a database other than the local SQLite default.

## Validation

```bash
uv run --extra dev pytest
uv run python -m compileall app
uv run pyright app scripts
uv run ruff check app scripts
```

Before shipping a model change, create an Alembic migration and validate a clean upgrade with `uv run alembic check`. The repository [README](../README.md) documents the complete migration and deployment workflow.

## Local verification timing

The gate runner keeps all checks by default and prints each gate's elapsed seconds.
Use selected gates during a focused change; a selected run is explicitly partial:

```bash
# From the repository root
bash docs/plans/2026-09-28-jira-replacement/verify-all.sh --gates BE,TYPE,LINT
bash docs/plans/2026-09-28-jira-replacement/verify-all.sh --gates FE-TEST,FE-TYPE
# Milestone/release verification: all gates
bash docs/plans/2026-09-28-jira-replacement/verify-all.sh
```

For a narrow backend loop, use `uv run --extra dev pytest -q --durations=10 tests/<relevant_file>.py`.
The shared SQLite fixture builds an empty schema once and copies it into an independent
in-memory database per test; records, connections and commits remain isolated. Migration
and PostgreSQL tests retain their own real setup. See the [performance investigation](../docs/verification/2026-09-30-test-performance.md).

## Repeatable live model evaluations

Model settings are resolved by `app/core/model_env.py` (shared by `Settings` and evals): process environment > `backend/.env` > repository root `.env`; within one source the native `RDTOOLS_AI__PROVIDERS__OPENAI__*` names beat the `CPA_*` aliases. With `CPA_BASE_URL`, `CPA_API_KEY`, and `CPA_MODELS` in the repository root `.env`:

```bash
uv run --frozen python -m evals.runner --live --trials 3 --max-calls 21
```

This runs seven synthetic component cases through application interfaces and saves all trials as JSON/Markdown under `evals/results/`. Default pytest stays offline: the test suite sets `RDTOOLS_DOTENV_DISABLED=1` so developer `.env` files are never read (and no real provider is called). See the [evaluation guide](../docs/verification/eval-dataset.md) for configuration, limits, graders, failure codes, and scope.
