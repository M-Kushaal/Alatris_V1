# Alatris AI — High-Level Design

> Containers, components, sequence flows, and non-functional requirements
> Engineering Reference | Confidential | v1.0 | June 2026

**Scope of this document.** The architecture between the master document and the LLD:
what services exist, what lives inside each, how they talk to each other and to the outside
world, and the runtime flows for the four critical paths. Read the master document first.

> _Markdown transcription of `Alatris_HLD.pdf` for in-repo reference. The PDF is the
> formatted original; this file is the source of truth for grep/diff/links from code._

## Contents

1. System Context
2. Container Architecture
3. Components Inside the Backend
4. The Four Critical Runtime Flows
   - 4.1 Flow A: BCC Subscription (Scoping)
   - 4.2 Flow B: Item Processing
   - 4.3 Flow C: Query
   - 4.4 Flow D: Backfill on Connect
5. Non-Functional Requirements
6. External Integration Contracts

---

## 1. System Context

`ALATRIS AI` sits at the centre and talks to:

- **Microsoft 365 / Graph API** — delta + webhooks
- **Google Workspace** (Gmail, Drive APIs) — poll + push
- **Inbound email service** (BCC ingest mailbox) — inbound parse webhook
- **LLM gateway providers** (Gemini, Groq, escalation tiers) — model calls
- **Deal team browser** — HTTPS + SSE
- **Observability** (Sentry, LLM traces)

## 2. Container Architecture

Four deployable units plus five managed stores. Each container is one Docker image; the API
and worker share a codebase and differ only in entrypoint.

```
web (Next.js on Vercel)
  │  REST + SSE
api (FastAPI on Railway) ──enqueue──> worker (Celery on Railway)
                          schedules──> beat   (Celery scheduler on Railway)
stores: PostgreSQL (Neon) · Redis (Upstash) · Qdrant Cloud · Neo4j AuraDB · Object store (R2)
```

| Container | Runtime | Responsibilities |
|---|---|---|
| web | Next.js, Vercel | All UI: database view, query chat with streaming, dashboards, review queue, scope-rules settings, onboarding. |
| api | FastAPI, Railway | REST endpoints, SSE streams, OAuth flows, webhook receivers (Graph change notifications, inbound BCC parse), enqueueing jobs. Never does heavy work inline. |
| worker | Celery, Railway | Everything slow: connector fetches, backfill, parsing, classification, chunking, embedding, entity work, backward scans, store fan-out, materialised-view refresh. |
| beat | Celery beat, Railway | Schedules: Gmail polling, Graph subscription renewal, drift reconciliation, nightly index health checks. |

> **The one rule between api and worker.** The api container answers in milliseconds or
> enqueues. Any operation that touches an external API, a model, or a file goes to the worker.
> This keeps the UI feeling instant regardless of pipeline load, and it is what lets free-tier
> model rate limits exist without users ever feeling them.

## 3. Components Inside the Backend

| Module | Contents |
|---|---|
| `core/` | Settings, DB session management, auth dependencies, the LLM gateway client with per-route tier config, encryption helpers for stored OAuth tokens. |
| `connectors/msgraph` | OAuth, Graph subscriptions (mail change notifications), delta queries, thread fetch by conversationId, Teams transcript discovery in OneDrive, SharePoint folder watch, backfill jobs. |
| `connectors/google` | OAuth, Gmail history sync and thread fetch, Meet transcript discovery in Drive, Drive folder watch, backfill jobs. |
| `connectors/ingest_mailbox` | Inbound-parse webhook handler: receives BCC and forwarded MIME, stores provisional item, extracts conversation identifiers, hands off to scoping. |
| `scoping/` | Subscription creation, participant propagation, the suggestion classifier (metadata-only model call), policy enforcement (auto vs suggest per firm), adoption metrics. |
| `pipeline/` | detect (file type), extract (Docling + vision fallback), classify (type, sub-type, data layer), chunk (per-type rules), embed. Pure functions where possible; orchestrated by worker tasks. |
| `intelligence/` | Entity extraction, alias-aware resolution, confidence routing, link writes, backward scan, structured extraction (term-sheet schema, deal-object updates), Neo4j sync, merge suggestions. |
| `retrieval/` | Intent classification, hybrid search (Qdrant + SQL filters), rerank, context assembly with data-layer tags, answer generation with citation enforcement, SSE streaming. |
| `routers/` | deals, items, query, views, suggestions, review, entities, auth, webhooks. Thin: validate, authorise, call services, enqueue. |
| `workers/` | Celery app, task definitions, retry policies, idempotency keys. |

## 4. The Four Critical Runtime Flows

### 4.1 Flow A: BCC Subscription (Scoping)

1. Banker BCCs `falcon@deals.alatris.ai` on an outbound email.
2. Inbound email service POSTs the MIME to `/webhooks/ingest-mail`.
3. **api** stores a provisional item (instant UI), extracts Message-ID, References, and recipient deal address; enqueues `subscribe_conversation`.
4. **worker** resolves the conversation in the banker's mailbox via Graph (conversationId) or Gmail (threadId), writes `conversation_subscriptions`, fetches the full thread, replaces the provisional copy with canonical messages, registers all participants in `deal_participants`.
5. Future messages on that thread arrive via Graph change notification or Gmail history sync, match the subscription, and flow straight into the pipeline. The buyer's replies never touch the ingest address.

### 4.2 Flow B: Item Processing

1. Item lands (sync, watched folder, or upload). Raw bytes to object storage; items row written; UI badge "processing".
2. **worker** runs extract, classify, chunk, embed; updates the items row; upserts vectors to Qdrant.
3. **worker** enqueues intelligence: extract references, resolve, route by confidence (above 0.85 auto-link, 0.5 to 0.85 review queue, below 0.5 stored hidden), structured extraction if the sub-type warrants, Neo4j sync.
4. If new entities were created, enqueue `backward_scan` per entity: embedding search over stored unresolved references, lightweight confirm call, retroactive links.

### 4.3 Flow C: Query

1. `POST /deals/{id}/query` opens an SSE stream.
2. Intent classified (Tier F). Entity mentions resolved against the graph for filter context.
3. Hybrid retrieve: Qdrant (deal-scoped, data-layer-tagged) plus SQL structured filters; merge; rerank; keep top set.
4. Quality-tier model generates under the answer rules: every claim cited, primary beats secondary with conflicts flagged, known gaps stated.
5. Tokens stream to the client; citation markers carry chunk ids; clicking opens the source passage.

### 4.4 Flow D: Backfill on Connect

1. OAuth completes for Microsoft or Google; tokens encrypted at rest.
2. Guided setup: pick the deal SharePoint/Drive folder; review suggested historical threads (search by participants and codename) and confirm in bulk; each confirmation creates subscriptions.
3. **worker** backfills: full thread fetches, folder scans, calendar pass marking meetings without transcripts as visible gaps.
4. Everything routes through Flow B. The deal is populated within the setup session; the user never sees an empty product.

## 5. Non-Functional Requirements

| Quality | Target and mechanism |
|---|---|
| Query latency | First streamed token within **1.5 s p50, 3 s p95**. Mechanism: retrieval under 800 ms, streaming generation, no cold starts (always-on api service). |
| Dashboard load | Under **2 s**. Mechanism: materialised views refreshed on ingest, server-rendered pages. |
| Ingest visibility | Item visible in UI within **2 s** of arrival (provisional), fully processed within **5 min p95**. |
| Sync freshness | New mail visible within **5 min** (webhooks for Graph; Gmail history polling at 2–5 min). |
| Accuracy posture | No silent uncertainty: every link carries confidence; medium goes to review; answers cite everything and state gaps. Extraction accuracy measured per item type against a blind-graded golden set before each release. |
| Security | TLS everywhere; AES-256 at rest; OAuth tokens encrypted with a KMS-held key; deal-level access control on every read path; audit log on scope changes and exports. |
| Privacy boundary | Client data only on paid, no-training model endpoints. Free tiers restricted to dev and synthetic data. |
| Availability | Single-region, no formal SLA in v1; PostgreSQL is the recovery anchor (Qdrant and Neo4j rebuildable). Daily Postgres snapshots. |
| Scale envelope (v1) | One firm, up to **15 concurrent deals**, up to **50k items**, up to **500k chunks**. All chosen stores hold this on entry tiers. |

## 6. External Integration Contracts

| System | Surface used | Notes |
|---|---|---|
| Microsoft Graph | `Mail.Read`, `Files.Read.All`, `OnlineMeetingTranscript.Read.All`; change notification subscriptions; delta queries | Subscriptions expire (max ~3 days for mail): beat renews them. Delta tokens stored per mailbox for drift-free sync. |
| Gmail API | `gmail.readonly`; `users.history.list`; `threads.get` | History id stored per mailbox; fall back to full sync if history expires. |
| Google Drive | `drive.readonly`; `changes.watch` or polling | Meet transcripts discovered in the Meet Recordings folder; deal folders watched. |
| Inbound email | Inbound-parse webhook (provider-agnostic: any service that POSTs raw MIME) | One address per deal under `deals.alatris.ai`; DKIM/SPF verified; sender must be a registered firm mailbox. |
| LLM gateway | One internal client; per-route model + tier config | Routes: classify, extract, resolve, vision, structured, answer, embed, rerank. Logged with latency, tokens, cost per call. |

> **Failure stance.** Every external call is retried with exponential backoff and an
> idempotency key; poison messages park in a dead-letter queue with an admin view. A connector
> outage degrades freshness, never correctness: PostgreSQL state is the truth, and reconciliation
> jobs close any gap when the connector returns.
