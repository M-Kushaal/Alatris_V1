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

## Going live (real models)

Model selection is env-driven (`alatris/core/gateway_config.py`); pinning a model
is an env change, never a code edit.

1. Set `GATEWAY_MODE=paid`, real provider keys, and `EMBEDDING_DIM` (e.g. 1536).
2. Discover the exact callable model ids for your keys and pin them:
   ```bash
   python -m uv run python scripts/list_models.py        # list callable ids
   # set ROUTE_<ROUTE>_MODEL / _PROVIDER in .env, then:
   python -m uv run python scripts/preflight.py          # validate + live cross-check
   ```
   The API/worker also fail fast at startup on a missing key, a still-mock
   `EMBEDDING_DIM`, or an empty route model id.
3. Re-embed the corpus at the real dimension (idempotent; safe to re-run):
   ```bash
   python -m uv run python scripts/reembed.py
   ```
   A live Qdrant collection whose vector size differs from `EMBEDDING_DIM` is
   refused at startup ("re-embed required") rather than failing mid-query.

## Health & readiness

- `GET /healthz` — always 200, with a per-store breakdown (db, redis, qdrant, neo4j).
- `GET /readyz` — 200 only when Postgres, Redis, and Qdrant are reachable, else 503.
  **Gate the web app and any deploy on `/readyz`.**

## Spend protection

`DAILY_SPEND_USD` sets a daily cost ceiling (0 = off); `LLM_RATE_PER_MIN` sets a
default per-route request rate (0 = off), overridable per route via
`ROUTE_<ROUTE>_RPM`. Costs are estimated from token usage × per-model price
(`DEFAULT_MODEL_PRICE_INPUT/OUTPUT`, or `MODEL_PRICE_<MODEL>_INPUT/OUTPUT`). When
the ceiling is hit, calls are refused with HTTP 429. Current-day spend and
per-route call counts are at `GET /v1/admin/spend`.

> **Also set a hard billing cap in the OpenAI and Google Cloud dashboards.** The
> app-level ceiling is best-effort (it fails open if Redis is down); the
> provider-side cap is the only fully reliable backstop.

## Authentication

All `/v1` data routes require a bearer JWT (HS256, signed with `JWT_SECRET`);
`/healthz`, `/readyz`, and verified webhooks are exempt. Tokens carry the subject
and workspace; deal routes additionally enforce that the principal's workspace owns
the deal (403 otherwise).
