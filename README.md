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

| Phase | Theme | Definition of Done (condensed) |
|-------|-------|--------------------------------|
| 0 | Foundation | Monorepo + compose stack boots; `/healthz` reports real DB/Redis connectivity; CRUD for deals (`/v1/deals`) backed by entities table; CI green (lint, types, migrations, tests, image builds); web shell lists/creates deals. |
| 1 | Ingestion | Email/document ingest into object store; classify + extract pipeline (Celery tasks); items attach to deals; `item_count` reflects real counts. |
| 2 | Structuring | Entity resolution and normalization; valuation ranges and active-buyer tracking populated; structured extraction into the entities/metadata model. |
| 3 | Graph & relationships | Optional Neo4j graph (feature-flagged via `NEO4J_ENABLED`); party/relationship modeling; cross-deal links. |
| 4 | Retrieval & reasoning | Vector search (Qdrant) + rerank; answer route over deal corpus with citations; vision route for scanned docs. |
| 5 | Hardening & launch | AuthZ, rate limits, observability, paid gateway mode; production deploy + runbooks; security review. |

## Configuration

All configuration is via environment variables — see [`.env.example`](.env.example)
for every supported key. Secrets are **never** committed; provide them through the
environment only.
