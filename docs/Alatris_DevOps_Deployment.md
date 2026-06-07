# Alatris AI — DevOps & Deployment

> Environments, platforms, CI/CD, observability, costs, and the scaling path
> Engineering Reference | Confidential | v1.0 | June 2026

**Operating principle.** Maximum user experience at minimum cost. Concretely: no cold starts on
anything user-facing, managed free tiers for every data store until limits bite, paid model
endpoints for anything touching client data, and a deliberate migration path so nothing chosen now
blocks scaling later.

> _Markdown transcription of `Alatris_DevOps_Deployment.pdf` for in-repo reference._

## Contents

1. Environments
2. Platform Decision: Railway vs Render
3. Production Topology
4. CI/CD Pipeline (GitHub Actions)
5. Secrets and Configuration
6. Observability
7. Cost Posture
8. Scaling Path and Upgrade Triggers
9. Backup, Recovery, and Security Checklist

---

## 1. Environments

| Env | Definition |
|---|---|
| local | docker-compose: api, worker, beat, Postgres, Redis, a local Qdrant container; Neo4j optional locally (feature-flagged); mock LLM gateway mode for offline work. |
| staging | Mirrors production topology on the same platforms, separate projects and databases, synthetic data only. Free model tiers allowed here. |
| production | Real client data. Paid model endpoints only. Access restricted; all secrets in the platform secret manager. |

## 2. Platform Decision: Railway vs Render

Both deploy Docker services from a monorepo. The decision turns on three things: cold starts,
background workers, and pricing shape.

| Criterion | Railway | Render |
|---|---|---|
| Free tier shape | Trial credit, then usage-based billing from roughly $5/month; no always-free web tier. | Free web services exist but spin down on idle, causing cold starts of tens of seconds. |
| Cold starts | None on paid usage-based services; small always-on containers are cheap. | None only on paid instances (from about $7/service/month). |
| Background workers | First-class: worker and beat are just more services in the same project, sharing env and private networking. | Background workers are paid-only; no free worker tier. |
| Monorepo multi-service | Strong: several services from one repo with per-service root and Dockerfile. | Supported via `render.yaml` blueprints. |
| Cron | Built-in cron schedules per service. | Cron jobs supported (paid). |
| Pricing shape | Usage-based (CPU/RAM seconds): cheap while small, scales with load. | Fixed per-service tiers: predictable, slightly more rigid. |

> **Verdict — Railway for api, worker, and beat.** The deciding factor is the UX north star:
> Render's free web tier spin-down means a banker's first request of the morning hangs for half a
> minute, which is unacceptable, and once you pay on Render the worker and cron costs roughly match
> Railway's usage bill anyway. Render remains the fallback if Railway pricing or reliability
> disappoints; the Dockerfiles are platform-neutral, so switching is a day, not a rewrite. The
> frontend goes to **Vercel** regardless (free tier, no spin-down for static and edge-rendered
> routes, preview deploys per PR).

## 3. Production Topology

```
Vercel: web (Next.js)
   │ HTTPS
Railway: api (FastAPI, always-on) ──enqueue──> Railway: worker (Celery)
                                              └─> Railway: beat (scheduler)
stores: Neon Postgres · Upstash Redis · Qdrant Cloud · AuraDB Neo4j · R2 objects
```

| Service | Host / tier | Notes |
|---|---|---|
| web | Vercel free | SSR dashboards, SSE proxying to api; upgrade only if bandwidth limits bite. |
| api | Railway, small always-on | Stateless; scale by replica count later. |
| worker | Railway, small always-on | Concurrency tuned to provider rate limits; scale replicas before size. |
| beat | Railway, minimal | One instance only, ever. |
| PostgreSQL | Neon free, then Launch tier | Branching makes staging databases trivial; daily snapshots on from day one. |
| Redis | Upstash free | Broker + counters; tiny footprint. |
| Qdrant | Qdrant Cloud free 1 GB | Holds roughly 500k chunks at 1024-dim with payloads; upgrade at the limit. |
| Neo4j | AuraDB Free | Node/edge caps are fine for v1; rebuildable, so zero risk. |
| Objects | Cloudflare R2 | S3-compatible, free egress, generous free storage. |

## 4. CI/CD Pipeline (GitHub Actions)

1. **On every push and PR:** lint (ruff, eslint), type-check (mypy, tsc), unit tests, build both Docker images.
2. **On PR:** Vercel preview deploy of web; ephemeral Neon branch database for integration tests against the real schema; golden-set extraction tests run against the mock gateway.
3. **On merge to main:** push images; deploy api, worker, beat to Railway staging; run Alembic migrations (expand-and-contract discipline: additive first, destructive only after code no longer references); smoke tests (health, auth, one end-to-end item through the pipeline with synthetic data).
4. **Promote to production:** manual approval step; same images, production env; migrations run as a release phase before traffic shifts.

> **Quality gates that block a release.** Golden-set extraction accuracy below the previous
> release; any answer-generation test producing an uncited factual claim; p95 query-first-token
> above 3 s in staging smoke.

## 5. Secrets and Configuration

- All secrets live in the platform secret managers (Railway variables, Vercel env); nothing in the repo; local uses `.env` files that never commit.
- OAuth client secrets, provider API keys, the JWT signing key, and the token-encryption key are distinct entries; the **token-encryption key is the most sensitive object in the system** because it unlocks stored mailbox access tokens. Rotate quarterly; rotation re-encrypts stored tokens via a worker task.
- Per-route model and tier configuration is plain config (not secret), versioned in the repo, so a tier upgrade is a one-line PR.

## 6. Observability

| Layer | Tooling |
|---|---|
| Errors | Sentry (free tier) on web, api, and worker; release-tagged. |
| Logs | Railway and Vercel native logs; structured JSON from the apps with request ids and task ids for correlation. |
| LLM calls | A trace per call through the gateway: route, model, tier, latency, tokens, cost, truncated to exclude content in production. Langfuse-class tool, self-hosted or free tier. |
| Product metrics | The adoption instruments: thread-subscription rate per team, suggestion accept rate, time-to-first-value during onboarding, query latency percentiles, extraction accuracy per release. |
| Alerts | Dead-letter queue depth above zero for 15 minutes; sync staleness above 30 minutes; p95 first-token above 3 s; any provider error rate above 5%. |

## 7. Cost Posture

Estimates at pilot scale (one firm, a handful of active deals, low thousands of items per month).
These are planning figures, not quotes; verify current pricing before budgeting externally.

| Line | Monthly (approx.) | Driver |
|---|---|---|
| Railway (api + worker + beat) | $15 to $40 | Usage-based on small always-on containers. |
| Vercel, Neon, Upstash, Qdrant, AuraDB, R2 | $0 on entry tiers | Upgrade triggers listed in Section 8. |
| Model calls, pipeline routes (paid Flash-class) | $5 to $30 | Fractions of a cent per item; volume-driven. |
| Model calls, answer route (quality tier) | $10 to $60 | Per-query; the one line that grows with engagement, which is the good problem. |
| Inbound email service | $0 to $15 | Volume of BCC/forward traffic. |
| Sentry, traces | $0 | Free tiers suffice at this scale. |
| **Total** | **roughly $30 to $150** | Before any paid store upgrades. |

> **The non-negotiable cost rule.** Free model tiers are for development, demos, and synthetic
> data only. Free-tier terms commonly permit the provider to use submitted content to improve their
> services, which is incompatible with confidential deal data. Every call carrying real client data
> runs on paid, no-training endpoints. Paid Flash-class pricing makes this rule nearly free to
> follow; verify each provider's current data-use terms before launch.

## 8. Scaling Path and Upgrade Triggers

| Trigger | Action |
|---|---|
| Qdrant free 1 GB filled | Move to the smallest paid cluster; no code change. |
| AuraDB node/edge caps | Paid Aura tier, or self-host Neo4j on Railway; graph is rebuildable, so migration is a re-sync. |
| Neon free compute limits | Launch tier; later, read replica for dashboard reads. |
| Worker backlog at peak | Add worker replicas before sizing up; tasks are idempotent and horizontal. |
| Second customer firm | Workspace isolation is already in the schema; add per-workspace key scoping and the multi-tenant onboarding flow (Phase 6 work). |
| Enterprise security demands | SOC 2 program start; single-tenant deployment option; this is the planned migration to AWS/GCP primitives, and the Docker-neutral setup keeps it a lift, not a rewrite. |

## 9. Backup, Recovery, and Security Checklist

- **PostgreSQL:** daily automated snapshots plus point-in-time recovery on the paid tier; quarterly restore drill into a scratch branch (a restore never tested is not a backup).
- **Qdrant and Neo4j:** no backups needed; rebuild from PostgreSQL via the reconcile job; document and test the rebuild runbook once.
- **Object store:** R2 versioning on; raw files are the only unrecoverable artifact, so this is the second backup priority after Postgres.
- TLS everywhere; AES-256 at rest on every store (platform-provided); OAuth tokens application-encrypted on top.
- Deal-level authorisation on every read path, enforced in one API dependency, tested explicitly.
- **Audit log:** scope changes, suggestion accepts and rejects, exports, and auth events; immutable append table in Postgres.
- **Webhook hardening:** DKIM/SPF verification on inbound mail; Graph clientState validation; replay-window checks.
- **Offboarding:** a delete-deal runbook that removes items, chunks, vectors, graph nodes, raw files, and subscriptions, with a completion report; firms will ask for this in the first security conversation.
