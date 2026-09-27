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

## Repeatable live model evaluations

With `CPA_BASE_URL`, `CPA_API_KEY`, and `CPA_MODELS` in the repository root `.env`:

```bash
uv run --frozen python -m evals.runner --live --trials 3 --max-calls 21
```

This runs seven synthetic component cases through application interfaces and saves all trials as JSON/Markdown under `evals/results/`. Default pytest stays offline. See the [evaluation guide](../docs/verification/eval-dataset.md) for configuration, limits, graders, failure codes, and scope.
