# Alatris — Working Notes & Progress

> Living handoff doc. Last updated: 2026-06-07.
> Authoritative spec = `docs/Alatris_Master_Technical_Document.pdf` (v2.0) + the
> companion markdown (`docs/Alatris_HLD.md`, `Alatris_LLD.md`, `Alatris_DevOps_Deployment.md`).

## 1. What this is
AI-native M&A deal workspace: ingest deal documents → structure them → query in
plain language with cited answers. Monorepo: `apps/api` (FastAPI + Celery),
`apps/web` (Next.js 16 / React 19 / Tailwind v4 / shadcn-base-ui / TanStack Query).

## 2. Phase status (Master §8 plan)
| Phase | Theme | Status |
|---|---|---|
| 0 | Foundation | ✅ done (committed + pushed) |
| — | Schema alignment to LLD (migration 0002) | ✅ done (committed + pushed) |
| 1 | Ingestion core | ✅ done + **hardened to spec (Tier-A)**: real parsers (pypdf/python-docx/openpyxl/bs4/extract-msg), magic-byte detect, eml attachments→child items, classification confidence/uncertain, rich term-sheet `{value,source_quote,confidence,flagged}`, pipeline_stage, upload caps, status filter + cursor pagination, retry endpoint, **per-file upload progress**, **post-upload confirm dialog**, **golden set + demo-set generator + classification eval + consistency check**, **virtualised TanStack data-table (general + structured Term Sheets columns)**, **per-item content overview + in-document search** (`GET /v1/items/{id}/content`), **`/items/{id}/file` + `signed_url`**, **`.txt` transcript speaker-turn parsing** |
| 2 | Query & retrieval | ✅ done + **hardened to spec (Tier-A)**: structured + keyword retrieval legs, context token budget + failed-item gap, citation validation (uncited/invalid on `done`), `query_log` (migration 0003), `GET /v1/chunks/{id}`, **answer eval harness + `questions.yaml`**, **SSE `error` event** |
| — | Structured extraction + dashboard + premium UI haul | ✅ done |
| 3 | Intelligence layer | ✅ **built (Tier-A)**: reference extraction (header + body), confidence-routed resolution, **backward scan** (refs collection, worker-path debounce), entity-merge suggestions (transactional accept, never auto), deal `active_buyers`, entity-aware retrieval + 1-hop facts block, **Neo4j write-behind wired into the pipeline** (entity/CO_OCCURS/WORKS_AT/BUYER_IN) behind `NEO4J_ENABLED` safe-off + `reconcile_graph` + `python -m alatris.intelligence.graph_sync --rebuild` + compose `intelligence` profile, migration 0004, full API, **/review UI + entity drawer + party chips**, `eval_entities.py` (extraction P/R + resolution accuracy), Exit-Gate proof tests (zero auto-links <0.85; entity items span types). Deferred (need model/live Neo4j): real-model P≥0.9 on a ≥20-item golden set, live Neo4j 2-hop + reconcile-restores-drift run |
| 4 | Auto-ingest & scoping | ✅ **compliance core built (Tier-A)**: Fernet token crypto (key-versioned, plaintext-scan tested), migration 0005 (connections, coverage_gaps, audit_log, ingest_addresses, metrics_daily), **provider-agnostic ingest-mail webhook** (DKIM/SPF + registered-sender + Message-ID replay → 403/dedup), MIME parser (BCC vs forward), **scoping routing matrix** (participant auto/suggest · codename classifier metadata-only · drop), **suggestion preview stores sender/subject/date ONLY** (no body), Message-ID dedup, append-only audit, coverage_gaps→answer context, `/scope` compliance UI + scope/sync/adoption API. Deferred (need real tenant/keys): MS Graph + Gmail OAuth + thread fetch/change-notifications/delta/Teams-Meet transcripts, backfill wizard, live sandbox checklist |
| 5 | Dashboards & polish | 🟡 partially delivered early via the UI haul |

**The one remaining "fake":** every model route is mocked (`GATEWAY_MODE=mock`).
Classification, embeddings, rerank, and answer generation are **deterministic
stand-ins** behind the gateway seam. Making the intelligence real = wiring a real
LLM into the gateway's `paid` mode (needs an API key). Everything else is real.

**Exit-Gate status.** Every *buildable-without-a-key* gap is now closed (golden
set, demo-set generator, eval harnesses, consistency check, per-file progress,
confirm dialog). The gates are not yet *signed off* because the remaining
criteria are model-dependent and need a real key: classification ≥90% and answers
≥90% on a real run, latency p50/p95 targets, and real vision for scanned PDFs.
The eval scripts are written to produce exactly those numbers the moment
`GATEWAY_MODE=paid` is wired — see §6.

## 3. Git / commit state ⚠️
- Branch: **`phase-1-ingestion-core`** (tracks `origin`, GitHub `Dawar13/Alatris_V1`).
- Pushed commits: `docs` → `schema (0002)` → `feat(phase-1)`.
- **UNCOMMITTED in working tree:** all of Phase 2 (`alatris/retrieval/*`,
  `routers/query.py`, `schemas/query.py`, vector `search`), the structured
  extractor (`pipeline/structured.py` + runner wiring), and the entire web UI
  haul (theme, sidebar, top-bar, command-menu, deal-overview, term-sheet-matrix,
  deal-card, item-card, skeleton, ask-chat/database/deal-home restyle).
- **NEXT GIT STEP:** commit Phase 2 + structured extraction + UI haul (suggest 2–3
  commits: `feat(phase-2): query & retrieval`, `feat: term-sheet structured extraction`,
  `feat(ui): premium dashboard overhaul`), then push.

## 4. How to run locally (Docker-less dev)
No Docker/Redis/Postgres/Qdrant needed for dev — uses SQLite + inline ingest +
in-memory vectors + mock gateway.

```bash
# --- backend (from apps/api) ---
# 1. create the dev SQLite schema (alembic is Postgres-only, so use create_all):
mkdir -p .alatris_storage/objects
DATABASE_URL="sqlite+aiosqlite:///./.alatris_storage/dev.db" uv run python - <<'PY'
import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from alatris.models import Base
async def m():
    e = create_async_engine("sqlite+aiosqlite:///./.alatris_storage/dev.db")
    async with e.begin() as c: await c.run_sync(Base.metadata.create_all)
    await e.dispose()
asyncio.run(m())
PY
# 2. run the API:
DATABASE_URL="sqlite+aiosqlite:///./.alatris_storage/dev.db" INGEST_MODE=inline \
  STORAGE_BACKEND=local LOCAL_STORAGE_DIR=./.alatris_storage/objects \
  VECTOR_BACKEND=memory GATEWAY_MODE=mock EMBEDDING_DIM=8 \
  CORS_ORIGINS=http://localhost:3000 JWT_SECRET=dev-only \
  uv run uvicorn alatris.main:app --host 127.0.0.1 --port 8000

# --- frontend (from apps/web) ---
npm install   # first time
npm run dev   # http://localhost:3000  (NEXT_PUBLIC_API_URL defaults to :8000)
```
- `/healthz` returns `degraded` in dev (no Redis) — harmless; inline mode needs no worker.
- Dev data persists in `apps/api/.alatris_storage/` (git-ignored). Vectors are
  in-memory → re-upload after an API restart (deals/items themselves persist).
- **Full stack** (Postgres/Redis/Qdrant/worker) is wired in `docker-compose.yml`
  for a Docker host: `cp .env.example .env && docker compose up --build`.

## 5. Verification (all green as of last run)
- API: `uv run ruff check . && uv run ruff format --check . && uv run mypy alatris && uv run pytest -q` → **69 passed**.
- Golden set: `uv run pytest tests/golden -q` (14 deterministic parse/chunk/classify assertions vs stored expectations).
- Evals (Exit-Gate scaffolding, runnable now): `uv run python scripts/eval_classification.py` (100% on the golden set, deterministic); `scripts/eval_answers.py --api …` (drives the live SSE endpoint, prints pass table + latency p50/p95); `scripts/check_consistency.py` (vector vs chunk count); `scripts/make_demo_set.py` (30-file batch).
- Offline migration render: `uv run alembic upgrade head --sql`.
- Web: `npm run lint && npm run build` (routes: `/deals`, `/deals/[id]`, `/ask`, `/database`).

## 6. Key architectural decisions
- **Gateway seam** (`core/gateway.py`): every model call routes through one client
  with per-route tiers. `mock` mode only today; `paid` mode = real models later.
- **Deterministic stand-ins** (swap for real models behind the gateway, no API change):
  - classify = keyword/extension heuristics (`pipeline/classify.py`)
  - embed = SHA1 hashing-trick unit vectors, `EMBEDDING_DIM=8` (`pipeline/embed.py`)
  - rerank = vector×lexical blend + primary bonus (`retrieval/rerank.py`)
  - answer = quote-and-cite composer following the answer rules (`retrieval/answer.py`)
  - extract (binary files) = gateway `vision` mock → placeholder text
  - **term-sheet structured fields = real regex parser** (`pipeline/structured.py`) — reads actual values, not hardcoded.
- **INGEST_MODE**: `worker` (prod: API enqueues Celery `process_item`, honors the
  HLD "API answers or enqueues" rule) vs `inline` (dev/tests: run pipeline in the
  request session — no broker/event-loop friction).
- **ObjectStore** (`core/storage.py`): protocol; `local` filesystem backend (shared
  compose volume); `s3` reserved.
- **VectorStore** (`core/vectors.py`): protocol; `InMemory` (cosine) + `Qdrant`
  backends. Qdrant uses `query_points` (NOT `search`, removed in qdrant-client 1.18);
  points keyed by `chunks.id` with LLD payload (deal_ids, item_type, sub_type, data_layer, item_ts).
- **Items never belong to deals** — linked via `item_entity_links(link_type='belongs_to_deal')`.
  Deal `item_count`/`last_activity_at` computed from those links.
- **Query flow** (`routers/query.py`): all DB work (deal check + hybrid retrieve +
  rerank + context) happens in the handler **before** streaming, so the SSE generator
  needs no live session. SSE events: `intent`, `token`, `citation`, `done`.
- **Schema**: single-workspace v1 → `DEFAULT_WORKSPACE_ID` Python column default;
  `items.source_ref` nullable with a **partial** unique index `WHERE source_ref IS NOT NULL`
  (so manual uploads can omit it).
- **Async SQLAlchemy gotcha**: server-default / `onupdate` columns expire after
  flush → must `await session.refresh(item)` before reading, or you hit MissingGreenlet.

## 7. Completed feature inventory
- **Deals**: create/list/get, generated ingest address, stage, mandate.
- **Ingestion**: drag-drop bulk upload → object store → detect/extract/classify/
  chunk(per-type LLD rules)/embed → Postgres + vector store; tabbed DB view; one-click
  reclassify; raw source viewer; processing→ready auto-poll.
- **Structured extraction**: term-sheet fields (buyer, price, currency, structure,
  consideration, earnout, escrow, exclusivity, governing law, conditions) parsed live.
- **Query**: intent classify → hybrid retrieve → rerank → context (data-layer tags +
  gap flags) → cited streamed answer (primary>secondary, conflict/gap flagged); `/ask`
  chat with live tokens, citation chips, source panel.
- **Dashboard (finance UX)**: "here's what we found" overview (metric tiles, buyers,
  value range), term-sheet **comparison matrix**, rich item cards, structured doc drawer.
- **Premium UI**: refined theme/surfaces/shadows, sidebar + breadcrumb top bar,
  **⌘K command palette**, skeletons, entrance motion.

## 8. What to execute next (in order)
1. **Commit & push** the uncommitted Phase 2 + structured extraction + UI haul (see §3).
2. **Decide the fork** (ask the user):
   - **(a) Wire a real LLM** into the gateway `paid` mode (needs API key). Highest
     value — turns embeddings + answer + classification real. Touch points: `core/gateway.py`
     `complete()`/add an `embed()`/streaming, then swap `pipeline/classify.py`,
     `pipeline/embed.py`, `retrieval/answer.py`, `pipeline/structured.py` to call it.
   - **(b) Phase 3 — Intelligence layer**: entity extraction on every item, alias-aware
     resolution, confidence routing (>0.85 auto / 0.5–0.85 review queue / <0.5 hidden),
     bidirectional linking + backward scan, optional Neo4j graph (`NEO4J_ENABLED`),
     entity-merge suggestions, review-queue UI. Schema tables already exist
     (`entities`, `entity_aliases`, `item_entity_links`).
   - **(c) Phase 4 — Connectors (MS Graph + Gmail/Drive)**: needs Azure AD app +
     Google OAuth consent + inbound-email provider; can't be verified Docker-less/mock.
3. Before Phase 1+ schema work, note the one open minor deviation: `items.data_layer`
   has no server default though LLD says `DEFAULT 'primary'` (deliberately deferred).

## 9. File map (where things live)
- Backend pipeline: `apps/api/alatris/pipeline/{detect,extract,classify,chunk,embed,structured,runner}.py`
- Retrieval: `apps/api/alatris/retrieval/{intent,retrieve,rerank,context,answer}.py`
- Infra abstractions: `apps/api/alatris/core/{storage,vectors,gateway,db,config,auth}.py`
- Routers: `apps/api/alatris/routers/{deals,items,query,health}.py`
- Models (9 tables): `apps/api/alatris/models/`
- Migrations: `apps/api/alembic/versions/{0001_initial,0002_align_schema_to_lld}.py`
- Tests: `apps/api/tests/test_{deals,items,pipeline,structured,retrieval,query,health,...}.py`
- Web pages: `apps/web/src/app/deals/{page,[id]/page,[id]/database/page,[id]/ask/page}.tsx`
- Web components: `apps/web/src/components/` (deal-card, item-card, deal-overview,
  term-sheet-matrix, ask-chat, command-menu, sidebar, top-bar, item-drawer, upload-zone, …)
- Web API client: `apps/web/src/lib/api.ts`; term-sheet helpers: `lib/term-sheet.ts`
- Theme: `apps/web/src/app/globals.css`
