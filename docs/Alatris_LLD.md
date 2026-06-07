# Alatris AI — Low-Level Design

> Schemas, API contracts, task definitions, chunking rules, and prompt designs
> Engineering Reference | Confidential | v1.0 | June 2026

**Scope.** The build-from artifacts: SQL DDL for the core tables, the Qdrant and Neo4j models,
the REST contract, Celery task catalogue, per-type chunking rules, confidence thresholds, the
prompt skeletons, error policy, and the frontend route map. Read the master and HLD first.

> _Markdown transcription of `Alatris_LLD.pdf` for in-repo reference. This is the authoritative
> source for the database DDL — the SQLAlchemy models and Alembic migrations must match it._

## Contents

1. PostgreSQL Schema (DDL)
2. Qdrant and Neo4j Models
3. REST API Contract
4. Celery Task Catalogue
5. Chunking Rules by Item Type
6. Confidence Routing and Answer Rules
7. Prompt Skeletons
8. Error Handling and Retry Policy
9. Frontend Route and Component Map

---

## 1. PostgreSQL Schema (DDL)

UUID primary keys throughout (`gen_random_uuid()`); `created_at` and `updated_at` on every table,
omitted below for brevity. `workspace_id` appears on every table for future multi-tenancy; v1 runs
one workspace.

```sql
CREATE TABLE items (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL,
  item_type TEXT NOT NULL CHECK (item_type IN ('email','document','transcript')),
  sub_type TEXT,                 -- term_sheet, cim, teaser, nda, ioi, loi, model, research, ...
  data_layer TEXT NOT NULL DEFAULT 'primary' CHECK (data_layer IN ('primary','secondary')),
  source TEXT NOT NULL,          -- msgraph, gmail, sharepoint, gdrive, ingest_mailbox, upload
  source_ref TEXT,               -- messageId / fileId / driveItemId (dedup key with source)
  file_path TEXT,                -- object-store key for the raw bytes
  content_text TEXT,
  status TEXT NOT NULL DEFAULT 'processing',   -- processing, ready, failed
  metadata JSONB NOT NULL DEFAULT '{}',        -- type-specific fields + unresolved_refs
  item_ts TIMESTAMPTZ            -- when the item itself was created (send date, file date)
);
CREATE UNIQUE INDEX uq_items_source ON items(source, source_ref) WHERE source_ref IS NOT NULL;
CREATE INDEX ix_items_meta ON items USING GIN (metadata);

CREATE TABLE entities (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL,
  entity_type TEXT NOT NULL CHECK (entity_type IN ('person','company','deal')),
  name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'confirmed',     -- confirmed, provisional
  metadata JSONB NOT NULL DEFAULT '{}'          -- deal object lives here for deals
);

CREATE TABLE item_entity_links (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  entity_id UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  link_type TEXT NOT NULL,       -- sent_by, sent_to, mentions, belongs_to_deal, research_for, ...
  confidence REAL NOT NULL,
  review_status TEXT NOT NULL DEFAULT 'auto',    -- auto, pending_review, confirmed, rejected
  UNIQUE (item_id, entity_id, link_type)
);

CREATE TABLE chunks (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  chunk_index INT NOT NULL,
  chunk_text TEXT NOT NULL,
  token_count INT,
  section_path TEXT              -- e.g. 'Financial Overview > Revenue'
);  -- embedding lives in Qdrant keyed by chunks.id

CREATE TABLE entity_aliases (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  entity_id UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  alias_text TEXT NOT NULL,
  alias_type TEXT NOT NULL       -- formal_name, email_address, email_domain, informal
);
CREATE INDEX ix_alias_text ON entity_aliases (LOWER(alias_text));

CREATE TABLE conversation_subscriptions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  deal_id UUID NOT NULL REFERENCES entities(id),
  provider TEXT NOT NULL CHECK (provider IN ('msgraph','gmail')),
  mailbox TEXT NOT NULL,         -- which firm mailbox the thread lives in
  conversation_ref TEXT NOT NULL,-- conversationId or threadId
  subscribed_via TEXT NOT NULL,  -- bcc, forward, suggestion, manual
  UNIQUE (provider, mailbox, conversation_ref)
);

CREATE TABLE deal_participants (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  deal_id UUID NOT NULL REFERENCES entities(id),
  entity_id UUID REFERENCES entities(id),
  email_address TEXT NOT NULL,
  source TEXT NOT NULL,          -- thread, manual
  policy TEXT NOT NULL DEFAULT 'suggest',        -- auto_ingest, suggest
  first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (deal_id, email_address)
);

CREATE TABLE scope_suggestions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  deal_id UUID NOT NULL REFERENCES entities(id),
  provider TEXT NOT NULL,
  item_ref TEXT NOT NULL,        -- message or thread reference, NOT ingested content
  reason TEXT NOT NULL,          -- codename_match, participant_match, attachment_shape
  preview JSONB,                 -- sender, subject, date only
  status TEXT NOT NULL DEFAULT 'pending'         -- pending, accepted, rejected
);

CREATE TABLE sync_state (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  provider TEXT NOT NULL, mailbox TEXT, resource TEXT,
  cursor TEXT,                   -- delta token / historyId / page token
  last_synced_at TIMESTAMPTZ,
  UNIQUE (provider, mailbox, resource)
);
```

> **Privacy detail in `scope_suggestions`.** Suggestions store only a reference and a metadata
> preview (sender, subject, date), never the message body. Content is fetched and persisted only
> after a human accepts. This keeps the compliance sentence true: nothing enters Alatris without
> an explicit flag.

## 2. Qdrant and Neo4j Models

### 2.1 Qdrant Collection: `chunks`

One collection, cosine distance, vector size set by the chosen embedding model (1024 default).
Point id equals `chunks.id`.

| Payload field | Use |
|---|---|
| `item_id`, `item_type`, `sub_type` | Filter by kind (only term sheets, only transcripts). |
| `data_layer` | Primary-over-secondary at retrieval time. |
| `deal_ids` (array) | Deal scoping on every query; populated from `belongs_to_deal` links. |
| `entity_ids` (array) | "Only chunks involving Apex Capital." |
| `item_ts` | Recency filters and timeline queries. |

### 2.2 Neo4j Graph Model

Nodes: `(:Person {pg_id, name})`, `(:Company {pg_id, name})`, `(:Deal {pg_id, name, stage})`.
Edges mirror `item_entity_links` aggregated entity-to-entity:

- `(:Person)-[:WORKS_AT]->(:Company)`
- `(:Company)-[:BUYER_IN {status}]->(:Deal)`
- `(:Person)-[:PARTICIPANT_IN]->(:Deal)`
- `(:Person)-[:CO_OCCURS {weight, last_seen}]->(:Person)`

Edge weight increments with each co-occurring item; powers connection-strength queries and the
network visual. Sync is write-behind from PostgreSQL; `pg_id` is the join key; a nightly
reconciliation job rebuilds drifted nodes.

## 3. REST API Contract

All routes under `/v1`, JWT auth, deal-level authorisation enforced in a dependency. Errors follow
RFC 7807 problem+json.

| Endpoint | Behaviour |
|---|---|
| `POST /auth/{ms\|google}/start`, `/callback` | OAuth flows; tokens encrypted at rest; returns app session JWT. |
| `POST /deals` · `GET /deals` · `GET /deals/{id}` | Create with codename + mandate type; list; detail returns the deal object (stage, buyers, valuation range). |
| `POST /deals/{id}/items` | Manual upload (multipart, bulk). Returns provisional items immediately. |
| `GET /deals/{id}/items?type=&sub_type=&q=` | The database view feed: paginated, filterable, sortable. |
| `GET /items/{id}` · `PATCH /items/{id}` | Detail with extracted fields and source file URL; PATCH for reclassification (type, sub_type, data_layer). |
| `POST /deals/{id}/query` | SSE stream: token events + citation events (chunk_id, item_id, span). |
| `GET /deals/{id}/views/pipeline \| termsheets \| timeline` | Materialised dashboard feeds; instant reads. |
| `GET /deals/{id}/suggestions` · `POST /suggestions/{id}/accept\|reject` | The scoping stray-catcher queue; accept triggers fetch + subscribe. |
| `GET /review-queue` · `POST /links/{id}/confirm\|reject` | Medium-confidence links awaiting a human. |
| `GET /entities/{id}` · `GET /entities/{id}/items` | Entity profile and everything linked to it. |
| `GET /merge-suggestions` · `POST /merge-suggestions/{id}/accept\|reject` | Entity merge proposals; accept consolidates aliases and links. |
| `GET /deals/{id}/scope` · `PATCH /deals/{id}/scope` | The compliance screen: active subscriptions, participants, policies; editable. |
| `POST /webhooks/ingest-mail` | Inbound MIME from the email service (DKIM/SPF verified, sender must be a registered firm mailbox). |
| `POST /webhooks/msgraph` | Graph change notifications (validationToken handshake + clientState check). |
| `GET /sync/status` | Last-sync times and counts per connector; powers the sync indicator. |

## 4. Celery Task Catalogue

| Task | Does |
|---|---|
| `process_item(item_id)` | extract, classify, chunk, embed, Qdrant upsert, then enqueue `run_intelligence`. Idempotent on item status. |
| `run_intelligence(item_id)` | Entity extraction, resolution, confidence routing, link writes, structured extraction by sub-type, deal-object update, Neo4j sync, enqueue `backward_scan` for any new entity. |
| `backward_scan(entity_id)` | Embedding search over stored unresolved references, Tier F confirm call per candidate, retroactive links. |
| `subscribe_conversation(...)` | Resolve thread in mailbox, write subscription, fetch full thread, register participants, enqueue `process_item` per message. |
| `sync_msgraph(mailbox)` / `sync_gmail(mailbox)` | Delta or history pull; route messages on subscribed conversations (or auto-policy participants) into `process_item`; metadata-only pass of the rest through the suggestion classifier. |
| `watch_folders()` | SharePoint and Drive deltas on registered deal folders. |
| `backfill_connector(connection_id)` | Historical threads, folder scan, calendar gap pass. Chunked with progress events for the onboarding UI. |
| `renew_graph_subscriptions()` | Beat-scheduled; Graph mail subscriptions expire in about 3 days. |
| `refresh_views(deal_id)` | Recompute pipeline, term-sheet matrix, timeline materialised views. Debounced per deal. |
| `reconcile_indexes()` | Nightly: PostgreSQL vs Qdrant vs Neo4j counts; rebuild drift. |

**Retry policy:** exponential backoff (max 5), per-task idempotency keys, dead-letter queue with an
admin list view. **Rate limiting:** model calls pass a token-bucket per provider tier so free-tier
limits queue instead of fail.

## 5. Chunking Rules by Item Type

| Type | Rule | Size guidance |
|---|---|---|
| Email | One chunk per message in the thread; quoted history stripped; `thread_id` and position in metadata. | As-is; split by paragraph only past 1,200 tokens. |
| Transcript | Chunk per speaker turn; merge consecutive short turns into topic segments. | 300 to 800 tokens. |
| Term sheet | One chunk per clause or numbered section; clause label into `section_path`. | Clause boundary wins over size. |
| CIM / long docs | Chunk per heading section; full heading trail in `section_path`. | 400 to 900 tokens with one-sentence overlap. |
| Research (secondary) | Same as long docs; `data_layer=secondary` flows into the Qdrant payload. | Same. |

Semantic boundaries always beat the size target: one complete clause at 1,100 tokens outranks two
half-clauses at 550.

## 6. Confidence Routing and Answer Rules

- **Resolution confidence above 0.85:** auto-link (`review_status=auto`). Between 0.5 and 0.85:
  link created, `review_status=pending_review`, surfaced in the queue. Below 0.5: no link; the
  reference stays in `items.metadata.unresolved_refs` with its embedding.
- **Entity merge:** never automatic. Same-type entities with alias overlap or high name+context
  similarity produce a merge suggestion; a human accepts.
- **Answer generation rules** (enforced in the system prompt and checked post-hoc): every factual
  claim carries a citation marker bound to a chunk id; when primary and secondary conflict, answer
  from primary and state the conflict; when a relevant gap is known (a calendar meeting with no
  transcript, a thread that went silent), state it; no recommendations, only comparisons.

## 7. Prompt Skeletons

### 7.1 Entity Extraction (Tier F, every item)

```
SYSTEM: You extract entity references from M&A deal documents. Output JSON only,
matching the schema. Be exhaustive; include indirect references ("their CFO",
"the Nordic fund we met in Oslo") when context identifies them.
SCHEMA: { "references": [ { "raw_text": str, "inferred_name": str|null,
"entity_type": "person"|"company"|"deal", "attributes": {role?, company?,
sector?, geography?, email?}, "relationship": "author"|"recipient"|
"mentions"|"discusses", "quote_context": str } ] }
USER: <item type, date, participants from headers> + <content_text>
```

### 7.2 Entity Resolution (Tier F/M, per reference)

```
SYSTEM: Decide whether the reference denotes one of the candidate entities.
Output JSON: { "match": entity_id|null, "confidence": 0..1, "reasoning": str }.
Prefer null over a forced match.
USER: REFERENCE: <raw_text + attributes + quote_context>
CANDIDATES: <top-k from alias search + embedding similarity, with metadata>
```

### 7.3 Term-Sheet Structured Extraction (Tier Q)

Target schema fields: `buyer_name, price_low, price_high, currency, structure (share|asset),
consideration_mix, earnout_terms, escrow_pct, escrow_months, exclusivity_days, conditions[],
timeline_to_close, governing_law, non_standard_terms[]`. Each field returns
`{value, source_quote, confidence}`; fields under 0.8 confidence render flagged in the matrix,
never silently.

### 7.4 Answer Generation (Tier Q)

```
SYSTEM: Answer only from the provided context. Cite every factual claim as
[chunk:<id>]. Context blocks carry data_layer tags: when primary and secondary
conflict, answer from primary and state the conflict explicitly. If the context
notes a known gap, state it. Compare; never recommend. If the context cannot
answer, say so plainly.
USER: QUESTION + CONTEXT BLOCKS (chunk_id, item title, date, data_layer, text)
+ KNOWN GAPS (meetings without transcripts in range, silent threads)
```

## 8. Error Handling and Retry Policy

| Failure | Handling |
|---|---|
| Parser failure on a file | Fall to vision extraction; if both fail, `items.status=failed` with reason; visible badge; manual retry button. |
| Model call rate-limited | Token bucket queues the task; free-tier limits convert to latency, never loss. |
| Graph subscription lapse | Beat renewal plus delta reconciliation on next sync; gap closed automatically. |
| Webhook delivery miss | Periodic delta/history sync is the backstop; webhooks are an accelerant, not the source of truth. |
| Qdrant or Neo4j divergence | Nightly reconcile counts; rebuild from PostgreSQL on drift. |
| Poison task | Five retries with backoff, then dead-letter queue with admin view and one-click requeue. |

## 9. Frontend Route and Component Map

| Route | Primary components |
|---|---|
| `/deals` | Deal list with stage badges; create-deal modal (codename, mandate type, ingest address shown). |
| `/deals/[id]` | Deal home: "here's what we found" summary, sync indicator, quick stats. |
| `/deals/[id]/database` | Tabbed virtualised tables (All, Emails, Term Sheets, Transcripts, Documents); upload zone; classification confirm dialog; item drawer with source viewer. |
| `/deals/[id]/ask` | Query chat: SSE stream renderer, citation chips opening a source panel at the exact passage. |
| `/deals/[id]/pipeline \| /termsheets \| /timeline` | The three dashboards from materialised views. |
| `/deals/[id]/graph` | Network visual (Cytoscape) over the Neo4j-backed endpoint. |
| `/deals/[id]/scope` | The compliance screen: subscriptions, participants with policy toggles, suggestion queue, audit trail. |
| `/review` | Cross-deal review queue: pending links and merge suggestions. |
| `/settings/connections` | Microsoft and Google OAuth status, mailbox list, backfill triggers. |
