# Alatris

AI-native deal workspace for M&A advisory: ingest, structure, and reason over deal
documents and parties across a phased build-out.

> **Docker is required** for the full local stack (api, worker, postgres, redis, qdrant).

## One-command local start

Bring up the backend stack (API + worker + Postgres + Redis + Qdrant):

```bash
cp .env.example .env       # then edit as needed
docker compose up --build
```

- API: http://localhost:8000  (health check at `/healthz`)
- Qdrant: http://localhost:6333

Run the web app **separately**, outside compose, so you get hot-module reload:

```bash
cd apps/web
npm install
npm run dev
```

- Web: http://localhost:3000  (talks to the API via `NEXT_PUBLIC_API_URL`)

## Repository layout

```
.
├── apps/
│   ├── api/        FastAPI backend + Celery worker (owned by the API slice)
│   └── web/        Next.js frontend (owned by the web slice)
├── infra/          Infrastructure mirrors / ops artifacts
├── docs/           Source PDFs and phase-end reports (see docs/README.md)
├── docker-compose.yml
└── .env.example
```

See [`docs/`](docs/README.md) for source material and the phase-end reports under
[`docs/reports/`](docs/reports/).

## Phases

The plan below mirrors §8 of the Master Technical Document (v2.0) in
[`docs/`](docs/Alatris_Master_Technical_Document.pdf), which is the authoritative source.
Phases are built in order, each independently testable; Phases 3 and 4 may run in parallel
after Phase 2 if capacity allows.

| Phase | Theme | Definition of Done (condensed) |
|-------|-------|--------------------------------|
| 0 | Foundation | Monorepo + compose stack boots locally and in staging; a row written via the API reads back; `/healthz` reports real DB/Redis connectivity; CRUD for deals (`/v1/deals`) backed by the entities table; CI green (lint, types, migrations, tests, image builds); empty web shell deploys on Vercel. |
| 1 | Ingestion core | Manual drag-and-drop upload (single + bulk) → extraction with vision fallback → classification (type/sub-type/data-layer) → semantic chunking → embedding, written to Postgres + Qdrant; tabbed database view with source/type badges; one-click reclassify; term-sheet fields visible. DoD: ~30 mixed deal files land correctly classified in the right tabs within minutes. |
| 2 | Query & retrieval | Intent classification; hybrid retrieval (Qdrant + SQL filters) + rerank; context assembly with data-layer tags; quality-tier answers that cite every claim (primary over secondary, conflicts/gaps flagged); SSE streaming with clickable citations. DoD: "what price did each buyer offer?" returns correct cited figures; first tokens ~1.5 s. |
| 3 | Intelligence layer | Entity extraction on every item with stored unresolved refs; resolution against entities + aliases; confidence routing (>0.85 auto, 0.5–0.85 review queue, <0.5 hidden); bidirectional linking with backward scan; optional Neo4j graph (feature-flagged via `NEO4J_ENABLED`); structured extraction into the deal object; merge suggestions (never auto-merge); review-queue UI. |
| 4 | Auto-ingest & scoping | Ingest mailbox + inbound-parse webhook; BCC/forward conversation subscriptions; Microsoft Graph + Gmail/Drive connectors; participant propagation with per-firm policy (auto-ingest vs suggest); suggestion queue; backfill on connect; sync-state tracking + visible sync indicator; adoption instrumentation. |
| 5 | Dashboards & polish | Buyer pipeline, term-sheet comparison matrix, and communication timeline from materialised views; "here's what we found" first-load summary; Neo4j network visualisation; the scope-rules/compliance settings screen; empty/loading/error states and UX polish. |

## Configuration

All configuration is via environment variables — see [`.env.example`](.env.example)
for every supported key. Secrets are **never** committed; provide them through the
environment only.
