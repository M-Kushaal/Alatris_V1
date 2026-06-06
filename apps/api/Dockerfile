# syntax=docker/dockerfile:1
FROM python:3.12-slim

# Install uv (standalone binary).
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first (better layer caching).
COPY pyproject.toml uv.lock* ./
RUN uv sync --no-install-project --no-dev || uv sync --no-dev

# Copy application source.
COPY . .
RUN uv sync --no-dev

EXPOSE 8000

# Default: serve the API. docker compose overrides `command` to run
# `alembic upgrade head` before uvicorn for the `api` service, and to run
# `celery -A alatris.workers.celery_app worker` for the `worker` service.
CMD ["uv", "run", "uvicorn", "alatris.main:app", "--host", "0.0.0.0", "--port", "8000"]
