# Alatris API (Phase 0)

FastAPI + SQLAlchemy 2 (async) + Celery backend for Alatris.

Managed with [uv](https://github.com/astral-sh/uv). On this environment invoke uv as
`python -m uv ...` because `uv` is not on PATH.

## Development

```bash
python -m uv sync
python -m uv run ruff check .
python -m uv run ruff format .
python -m uv run mypy alatris
python -m uv run pytest -q
```

Tests run Docker-less using SQLite (`aiosqlite`), `fakeredis`, and Celery eager mode.

## Runtime

- `alembic upgrade head` applies migrations against `DATABASE_URL`.
- `uvicorn alatris.main:app` serves the API.
- `celery -A alatris.workers.celery_app worker` runs the worker.

Docker compose overrides the image `CMD` to run `alembic upgrade head` before
`uvicorn` for the `api` service, and runs the celery worker for the `worker` service.
