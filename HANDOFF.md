# Alatris — Engineering Handoff

**Status:** The product's "brain" is **live and verified on real infrastructure** —
ingest → vector retrieval → grounded, cited answers, on real models + managed
databases. All work is on branch **`prod-hardening`** (pushed to GitHub); mock CI is
green (141 passed), `ruff` + `mypy` clean. **Not yet merged to `main`.**

---

## ✅ Done

### The brain (LLM layer)
- Model gateway runs in **paid mode** on a multi-provider setup: **Gemini**
  (`gemini-2.5-flash` / `gemini-2.5-flash-lite`) for classify/extract/resolve/rerank,
  **OpenAI** (`gpt-5-mini`, `text-embedding-3-small`) for structured/answer/embed.
  Gateway is **gpt-5-aware** (`max_completion_tokens`, no custom temperature).
- **Paid smoke test 5/5** on real models; **end-to-end proof** (`scripts/smoke_e2e.py`):
  create deal → ingest a term sheet → retrieve from Qdrant → streamed answer citing
  both facts with **0 uncited / 0 invalid citations** → clean delete.

### Managed databases integrated & verified
- **Neon (Postgres)** ✅ — connected; schema migrated to head (`alembic upgrade head`, 20 tables).
- **Qdrant Cloud** ✅ — connected; collection + payload indexes auto-created at dim 1536.
- **Upstash (Redis)** ✅ — connected.
- **Neo4j Aura** ❌ — driver installed & reaching the instance, but **auth rejected** (see TODO #1).

### Production hardening (Workstreams A–J, each committed)
- **A** — env-driven model config + fail-fast validation + `scripts/list_models.py` / `scripts/preflight.py`
- **B** — real `/healthz` (per-store) + `/readyz` gate + startup Qdrant dimension guard
- **C** — idempotent, resumable `scripts/reembed.py` with a final count check
- **D** — real JWT auth on all `/v1` routes + deal-level workspace access control
- **E** — Redis-backed rate limit + daily spend ceiling + `/v1/admin/spend`
- **F** — activated built-but-dead code: scoping `route_message` on the webhook,
  `backward_scan` via the worker, Celery **beat schedule** (nightly views + metrics
  rollup + neo4j reconcile), coverage-gap silence detection, real `SyncState` writer
- **G** — 4 concrete bug fixes (ingest-address collision, entity-filter ordering,
  WORKS_AT over-generation, cited onboarding summary)
- **H** — structured JSON logging + per-call LLM trace + request/task correlation ids + optional Sentry
- **J** — CI `ruff format --check`, secrets confirmed out of repo, full **delete-deal**
  lifecycle with audit

### Bugs that only real infrastructure surfaced (all fixed)
Neon URL auto-normalization (`postgresql://?sslmode` → asyncpg `?ssl`), an alembic
UUID-cast migration bug, Qdrant payload-index + point-id requirements, a `.env`
BOM-parsing corruption, a `/sync/status` timezone crash, and a flaky rate-limit test.

---

## ⏳ To do

### Blocking Neo4j only (ops, ~1 min)
1. Reset the password for Aura instance **`6e34fbae`** and set it in `.env` as
   `NEO4J_PASSWORD=`. Then run `uv run python scripts/verify_neo4j.py` (connectivity →
   write → 2-hop read → reconcile). Everything else works without it.
   *Note:* reconcile rebuilds entity **nodes** from Postgres; **edges** (CO_OCCURS /
   WORKS_AT / BUYER_IN) are written by the write-behind during ingestion.

### Before production deploy
2. Run **`uv sync --extra intelligence`** on the deploy host (the neo4j driver was
   pip-installed locally and isn't captured in the lockfile path used here).
3. **Start the worker + beat** processes (`celery -A alatris.workers.celery_app worker`
   and `... beat`). Code is ready; they aren't running.
4. **Object storage**: raw files are still on the **local filesystem**
   (`STORAGE_BACKEND=local`). Wire S3/MinIO for real persistence.
5. **Spend protection is off by default** — set `DAILY_SPEND_USD` / `LLM_RATE_PER_MIN`,
   AND set hard billing caps in the OpenAI / Google dashboards (the only fully reliable backstop).
6. **Sentry** is optional/guarded — install `sentry-sdk` and set `SENTRY_DSN` to activate.
7. **Open the PR** `prod-hardening` → `main` (not done yet).

### Quality / coverage (deferred)
8. Grow the entity golden set toward 20+ items and run `scripts/run_evals.py` against
   paid mode for the full Exit-Gate thresholds (classification / entity precision-recall /
   resolution accuracy / latency percentiles).
9. Run `scripts/reembed.py` if/when there is existing chunk data to backfill into Qdrant.

### Out of scope (other engineer's track)
10. The **connectors** — MS Graph / Google OAuth live thread sync
    (`apps/api/alatris/connectors/msgraph`, `.../google`). Full scoping & coverage-gap
    firing across synced threads activates when those land; what's reachable today
    (BCC / forward via the ingest webhook) is already wired.

---

## Quick reference

| Task | Command (from `apps/api`) |
|---|---|
| Offline tests (mock, no keys/network) | `uv run pytest -q` |
| Validate paid config + live model IDs | `uv run python scripts/preflight.py` |
| Live end-to-end proof | `INGEST_MODE=inline uv run python scripts/smoke_e2e.py` |
| Verify Neo4j | `uv run python scripts/verify_neo4j.py` |
| Consolidated evals vs thresholds | `uv run python scripts/run_evals.py` |
| Migrate schema | `uv run alembic upgrade head` |

**Gotchas**
- The app runs from `apps/api`; the dev `.env` lives at the **repo root**. Config loads
  `.env` from either location and is **BOM-tolerant** (`utf-8-sig`). Do not rewrite `.env`
  with a BOM (Windows PowerShell `Set-Content -Encoding utf8` adds one).
- On the current Windows box `uv` is not on PATH — invoke the venv directly:
  `apps/api/.venv/Scripts/python.exe -m pytest -q`.
- Going paid requires `GATEWAY_MODE=paid`, real keys, `EMBEDDING_DIM=1536`,
  `VECTOR_BACKEND=qdrant`; the API/worker fail fast at startup on misconfiguration.
- Secrets live only in `.env` (gitignored). `.env.example` documents every key,
  including Neon / Upstash / Qdrant Cloud / Neo4j Aura connection-string formats.
