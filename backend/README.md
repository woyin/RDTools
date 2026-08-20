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
