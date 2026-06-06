# Phase 0 — Foundation · End Report

- **Phase:** 0 — Foundation
- **Date:** 2026-06-07
- **Status:** ✅ **Complete** — code-complete and verified to the limit of this machine. Every check that does **not** require Docker was run and is green. The remaining items are container-/cloud-only and are wired into CI and `docker compose`, ready to run on a Docker host.

---

## 1. Summary

Phase 0 stands up the Alatris monorepo end to end:

- **`apps/api`** — a fully async FastAPI backend: pydantic-settings config, async SQLAlchemy 2 engine, all **9 tables** as models, an async Alembic migration that creates them, a real `/healthz` (DB `SELECT 1` + Redis `PING`), `POST/GET /v1/deals` backed by the `entities` table, a mock-mode LLM gateway, RFC 7807 errors, a Celery `ping` task, and empty packages for every future layer (connectors / scoping / pipeline / intelligence / retrieval).
- **`apps/web`** — a Next.js (App Router) + Tailwind + shadcn/ui + TanStack Query shell with the Alatris brand palette, a `/deals` list with a working **New-deal** dialog (shows the generated ingest address with a copy button), and a `/deals/[id]` basic dashboard (four stat cards + sync indicator + recent-items section).
- **Infra / root** — `docker-compose.yml` (postgres, redis, qdrant, api, worker; Neo4j commented out for Phase 3), `.env.example` (every config key), `.gitignore`, root `README.md`, and a GitHub Actions CI pipeline (api + web + docker-build) mirrored at `infra/github/ci.yml`.

**Build method:** the three slices were authored in parallel by separate agents against one pinned API contract, each self-verified, then **re-verified centrally by the orchestrator** (commands + outputs below) so nothing rests on an agent's self-report.

---

## 2. Definition-of-Done checklist (Section 9.7)

| # | DoD item | Status | Evidence |
|---|----------|--------|----------|
| 1 | `docker compose up` brings api+worker+postgres+redis+qdrant **healthy**; `/healthz` returns ok with real checks | 🟡 **Code-complete; needs Docker host** | `docker-compose.yml` authored & YAML-valid (5 services, healthchecks, depends_on `service_healthy`). `/healthz` implements real `SELECT 1` + Redis `PING` and returns `{"status":"ok","db":"ok","redis":"ok"}` under test. **This machine has no Docker** — the full multi-container boot must be run on a Docker host (or in CI, which provisions postgres+redis service containers). |
| 2 | Alembic migration creates **all 9 tables** on a fresh DB | ✅ **Verified** | `alembic upgrade head --sql` (offline render, no DB) emits `CREATE TABLE` for exactly the 9 tables + `alembic_version`. `Base.metadata` lists the same 9 → model↔migration parity. CI runs the real `alembic upgrade head` against `postgres:16`. |
| 3 | `POST /v1/deals` → `GET /v1/deals/{id}` round-trips; deal shows in web `/deals`; New-deal dialog works end to end | ✅ **Backend tested** / 🟡 **Web E2E needs running stack** | `test_deals.py` (3 tests) proves create→list→get round-trip + 404 problem+json. Frontend client (`lib/api.ts`) matches the backend `DealOut`/`{deals:[…]}` contract field-for-field (verified by reading both); `/deals` table + New-deal dialog + ingest-address copy are wired. Clicking through the live UI requires a running API+DB. |
| 4 | Celery **`ping`** task executes via the worker | ✅ **Task verified** / 🟡 **worker process needs Redis** | `test_celery_ping.py` (2 tests) runs the task in eager mode → returns `"pong"`. Running it through an actual `celery … worker` process needs a Redis broker (compose `worker` service / Docker). |
| 5 | **CI green**: lint, types, tests, builds | ✅ **All steps reproduced green locally** / 🟡 **CI run pending first push** | Backend: `ruff`✓ `ruff format --check`✓ `mypy` (40 files)✓ `pytest` **12 passed**✓. Frontend: `eslint`✓ `next build` ✓. CI workflow encodes exactly these + `alembic upgrade head` + docker builds. No GitHub remote yet, so the hosted run is pending the first push. |
| 6 | Web shell **deploys on Vercel** (empty ok) with brand palette visible | 🟡 **Build green + palette in place; deploy not performed** | `next build` produces a standalone bundle; brand palette registered as Tailwind v4 `@theme` tokens (`brand-purple`, `brand-orange`, …) and the `Alatris.` mark renders with the orange period. Connecting the Vercel project is a manual one-click step (no Vercel credentials in this environment). |

**Legend:** ✅ verified on this machine · 🟡 code-complete, requires Docker / a live service / a cloud account that is absent here (all wired and ready).

### Supporting checks (all ✅ locally)

| Check | Result |
|-------|--------|
| Monorepo layout matches Section 9.1 (`apps/{api,web}`, `infra/github`, `docs/reports`, root files) | ✅ |
| `.env.example` documents every config key | ✅ 15 core keys + all 8 model routes (`ROUTE_*_PROVIDER/MODEL/TIER`); 0 missing |
| `docker-compose.yml`, `.github/workflows/ci.yml`, `infra/github/ci.yml` parse as YAML; CI mirror byte-identical | ✅ |
| `.gitignore` ignores `.env`, caches, `node_modules`, `.next`, `.venv`; keeps `uv.lock` tracked | ✅ |
| Gateway `GATEWAY_MODE=mock` returns deterministic canned JSON per route (no network/keys) | ✅ |
| `git init` (branch `main`) | ✅ (not committed — left for you) |

---

## 3. What was built (by slice)

### `apps/api` — backend
- **App:** `main.py` app factory, CORS from settings, RFC 7807 handlers (ProblemException + HTTPException + validation → `application/problem+json`).
- **Core:** `config.py` (pydantic-settings + `@lru_cache get_settings()`), `db.py` (async engine + `get_session` dependency), `auth.py` (Phase 0 stub: pass-through `get_current_principal` / `require_deal_access`), `gateway.py` (route enum + `complete()` mock mode + no-op token-bucket placeholder), `problems.py`.
- **Models (9 tables):** `items, entities, item_entity_links, chunks, entity_aliases, conversation_subscriptions, deal_participants, scope_suggestions, sync_state` — all with `id/workspace_id/created_at/updated_at`, CHECK constraints for enums, UNIQUE constraints, and cross-dialect types (`sqlalchemy.Uuid`, `JSON().with_variant(JSONB,"postgresql")`). The `metadata` columns map to `item_metadata`/`entity_metadata` (reserved-word avoidance). GIN index on `items.metadata` and the functional `lower(alias_text)` index live in the migration.
- **Routers/services:** thin `health.py` + `deals.py`; business logic in `services/deals.py` (slugify, ingest-address build, entity↔DealOut mapping).
- **Workers:** `celery_app.py` (Redis broker/backend) + `tasks/ping.py`.
- **Tests (12):** Docker-less harness — SQLite (`aiosqlite`, in-memory `StaticPool`, `Base.metadata.create_all`), `fakeredis` for the `/healthz` Redis check, `task_always_eager=True` for Celery.
- **Migration:** async `alembic/env.py` (supports offline `--sql`), `versions/0001_initial.py` with Postgres-grade DDL.

### `apps/web` — frontend
- Scaffolded with `create-next-app` (Next 16.2.7 / React 19 / Tailwind v4 — "Next.js 14+" satisfied) + `shadcn` (button, card, table, badge, dialog, tabs, plus input/label/select for the form) + TanStack Query/Table.
- Layout shell: brand sidebar `Alatris.` (orange period), top bar, `QueryProvider`. Brand palette as `@theme` tokens.
- `/deals`: TanStack-Query table + New-deal dialog (codename + mandate select) → `POST /v1/deals` → shows ingest address w/ copy + invalidates the list.
- `/deals/[id]`: four zeroed stat cards, sync-indicator placeholder, empty recent-items section. (No Phase-5 views — intentionally.)
- Typed `lib/api.ts` (matches contract), standalone-output production `Dockerfile`.

### Infra / root / docs
- `docker-compose.yml`, `.env.example`, `.gitignore`, `README.md`, `.github/workflows/ci.yml` (+ mirror), `docs/README.md`, `docs/reports/TEMPLATE.md`, this report.

---

## 4. How to verify locally

```bash
# --- Backend checks (no Docker needed; uv on PATH or via `python -m uv`) ---
cd apps/api
uv sync
uv run ruff check . && uv run mypy alatris && uv run pytest -q   # 12 passed
uv run alembic upgrade head --sql                                # offline DDL for all 9 tables

# --- Frontend checks (no Docker needed) ---
cd apps/web
npm install
npm run lint && npm run build                                    # compiles, standalone output

# --- Full stack (requires Docker — NOT available on the build machine) ---
cp .env.example .env
docker compose up --build                                        # api+worker+postgres+redis+qdrant
curl http://localhost:8000/healthz                               # {"status":"ok","db":"ok","redis":"ok"}
# web (separate terminal, HMR, outside compose):
cd apps/web && npm run dev                                        # http://localhost:3000/deals
```

---

## 5. Known gaps / environment limitations

- **No Docker / Postgres / Redis / Qdrant on the build machine.** Everything container-dependent (full `docker compose up`, live `alembic upgrade head` against Postgres, the Celery worker process, web↔API click-through) is **code-complete and wired** but must be exercised on a Docker host or in CI. To compensate, the test harness is deliberately Docker-less (SQLite + fakeredis + eager Celery) and the migration was validated via offline SQL render.
- **CI not yet executed** — no GitHub remote / push has happened. Every CI step was reproduced green locally; the hosted run is pending the first push.
- **Vercel deploy not performed** — needs account credentials. The build is deploy-ready (standalone output, palette in place).
- **Stubs by design (Phase 0):** `auth.py` is a pass-through; the gateway only implements `mock` mode (`free`/`paid` raise `NotImplementedError`); the rate limiter is a no-op placeholder; per-route model config holds placeholders.
- `docs/` PDFs are placeholders — drop the four source PDFs in `docs/` when available.

---

## 6. Recommended next steps before Phase 1

1. On a Docker host: `cp .env.example .env && docker compose up --build`, then `curl /healthz`, create a deal via the web UI, and confirm the worker logs the `ping`. This closes DoD items 1, 3, 4 with live evidence.
2. Create the GitHub repo, push `main`, and confirm the CI run is green (closes DoD item 5 in the hosted environment).
3. Connect the Vercel project to `apps/web` (closes DoD item 6).
4. Make the initial commit (the repo is `git init`-ed but intentionally not committed).

---

## 7. Next phase

**Phase 1 — Ingestion core (manual upload).** Definition of Done: drop ~30 mixed files → all appear correctly classified in the right database-view tabs within minutes; raw file viewable; one-click reclassify; term-sheet fields visible. (Builds on the `pipeline/` + `items`/`chunks` foundations laid here.)

> **Per the build rules, work stops at the Phase 0 DoD. Phase 1 will not begin until you confirm.**
