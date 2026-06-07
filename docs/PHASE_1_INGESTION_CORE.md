# PHASE 1 — Ingestion Core (Manual Upload)

> Instructions for Claude Code. Read `ALATRIS_PROJECT_CONTEXT.md` first; it is the contract. This file is the complete specification for Phase 1. Build only what is listed here. Stop at the Exit Gate and report.

**Goal.** Drop a folder of deal files and watch them get processed, classified, chunked, embedded, and become browsable in the database view. This is the visible skeleton of the product.

---

## 1. Entry Gate (verify before writing any code)

No-go on any unchecked box:
- [ ] Phase 0 DoD fully green: compose stack healthy, `/healthz` real checks pass, all 9 tables migrate cleanly, deal create/list/get round-trips, Celery ping executes, CI green, web shell deployed.
- [ ] `GATEWAY_MODE=mock` returns deterministic canned responses for routes `classify`, `embed`, `structured`, `vision`.
- [ ] A scratch deal exists in the dev DB to attach test items to.

---

## 2. Scope Decisions for This Phase

- **Pulled forward deliberately:** term-sheet structured extraction (route `structured`) runs in Phase 1 when `sub_type=term_sheet`, because the Phase 1 exit test requires term-sheet fields visible in the table. The rest of intelligence (entities, links) remains Phase 3.
- **Status updates UI:** simple polling (TanStack Query `refetchInterval: 3000` while any item is `processing`). SSE for status comes later.
- **Auth:** keep the Phase 0 stub. Single workspace, no per-user permissions yet.

---

## 3. Build Instructions

### 3.1 Object storage (`core/storage.py`)
- Interface: `put(key, bytes) -> str`, `get(key) -> bytes`, `signed_url(key, ttl) -> str`.
- Backends by env: `OBJECT_STORE=local` (writes under `./data/objects`, signed_url returns an API streaming route) and `OBJECT_STORE=r2` (S3-compatible client from env keys). Local is default for dev and CI.
- Key convention: `{workspace_id}/{deal_id}/{item_id}/{original_filename}`.

### 3.2 Upload API
- `POST /v1/deals/{id}/items` multipart, accepts 1..N files (cap 50 per request, 25 MB per file; reject oversize with problem+json).
- For each file: store bytes, create `items` row (`status='processing'`, `source='upload'`, `source_ref=null`, `item_ts=null` until extraction infers it), enqueue `process_item(item_id)`.
- Respond immediately with the provisional item list (optimistic UI contract).
- `GET /v1/deals/{id}/items` — pagination (cursor), filters: `item_type`, `sub_type`, `data_layer`, `status`, free-text `q` on title/subject. Sort by `item_ts desc nulls last, created_at desc`.
- `GET /v1/items/{id}` — full detail including `metadata`, chunk count, signed file URL.
- `PATCH /v1/items/{id}` — reclassify: `item_type`, `sub_type`, `data_layer`. On sub_type change to/from `term_sheet`, re-enqueue structured extraction or clear extracted fields.
- `GET /v1/items/{id}/file` — streams the raw file (local backend) or 302 to signed URL (r2).

### 3.3 Pipeline modules (`pipeline/`)
**`detect.py`** — file-type detection via extension + magic bytes. Supported in Phase 1: `pdf`, `docx`, `eml`, `msg`, `txt`, `vtt`, `xlsx` (xlsx: extract sheet text only, no model work), `png/jpg` (route straight to vision). Unknown type → `status='failed'`, reason `unsupported_type`.

**`extract.py`** — per type:
- pdf/docx: Docling. Compute quality heuristics: `chars_per_page`, ratio of replacement/garbled characters, table coverage. If `chars_per_page < 200` or garbled ratio > 5 percent → vision fallback: render pages to images (pymupdf), gateway route `vision` per page, concatenate.
- eml: stdlib `email` parser; msg: `extract-msg`. Output: subject, from, to, cc, sent datetime (→ `item_ts`), plain-text body (strip HTML via `beautifulsoup4`), list of attachments. Each attachment becomes its own child item (`metadata.parent_item_id`), routed back through `process_item`.
- txt/vtt transcripts: parse speaker labels and timestamps (vtt cues; for txt, `Name:` line prefixes). Output speaker-turn list.
- Write extracted text to `items.content_text`; type-specific structure into `items.metadata` (email headers, transcript turns, page count).

**`classify.py`** — deterministic shortcuts first: eml/msg → `item_type='email'`; vtt → `transcript`. Everything else: gateway route `classify` with filename + first 1,500 chars → `{item_type, sub_type, data_layer, confidence}`. Below 0.7 confidence → still classify, but set `metadata.classification_uncertain=true` (UI shows the confirm dialog prominently).

**`chunk.py`** — rules exactly per project context Section 4 chunking table: email = one chunk per message (strip quoted history, keep `thread position` in metadata); transcript = speaker turns merged to 300–800 token topic segments; term sheet = per clause (numbered-section regex + heading detection), clause label → `section_path`; docs = per heading section 400–900 tokens with one-sentence overlap, full heading trail → `section_path`. Semantic boundary always beats size. Store rows in `chunks`.

**`embed.py`** — gateway route `embed`, batch 64, retry on rate limit (token bucket lives in gateway). Mock mode returns deterministic vectors (hash-seeded) so tests are stable.

**Qdrant module (`core/vectors.py`)** — `ensure_collection()` (cosine, dim from config), `upsert_chunks(chunks, payload)` with payload {item_id, item_type, sub_type, data_layer, deal_ids, entity_ids: [], item_ts}.

### 3.4 Term-sheet structured extraction (`pipeline/structured_termsheet.py`)
- Trigger inside `process_item` when final `sub_type='term_sheet'`.
- Gateway route `structured` with the schema from the LLD: buyer_name, price_low, price_high, currency, structure, consideration_mix, earnout_terms, escrow_pct, escrow_months, exclusivity_days, conditions[], timeline_to_close, governing_law, non_standard_terms[]. Every field `{value, source_quote, confidence}`.
- Store under `items.metadata.termsheet`. Fields with confidence < 0.8 must carry `flagged: true` (UI renders them flagged, never silently).

### 3.5 Celery orchestration (`workers/tasks/process_item.py`)
- `process_item(item_id)`: detect → extract → classify → chunk → embed → Qdrant upsert → (structured if term sheet) → `status='ready'`. Each stage updates `metadata.pipeline_stage` so the UI can show progress.
- Idempotent: re-running on a `ready` item is a no-op unless `force=true`; re-running on `failed` retries from the failed stage.
- Any exception: `status='failed'`, `metadata.failure={stage, reason}`; max 3 auto-retries with backoff for transient errors (network, rate limit); parse errors do not auto-retry.
- Bulk: uploads enqueue one task per item; worker concurrency handles parallelism. Never one giant task.

### 3.6 Frontend (`apps/web`)
- `/deals/[id]/database`: tabs All | Emails | Term Sheets | Transcripts | Documents (TanStack Table, virtualised). Columns per project context Section 5. Tab counts live.
- Upload zone (drag-drop + picker, multi-file) with per-file progress; new rows appear instantly with pulsing `processing` badge; poll while any processing.
- Classification confirm dialog after processing when `classification_uncertain` or on first upload batch: "Detected as Term Sheet from <buyer> — correct?" with type/sub_type/data_layer selects → PATCH.
- Item drawer: header meta, extracted term-sheet fields table (flagged fields highlighted orange), raw file viewer (pdf in iframe via file URL; text in pre), reclassify control, failure reason + Retry button (`POST /v1/items/{id}/retry` → re-enqueue).
- Term Sheets tab shows structured columns: buyer, price range, structure, earnout, escrow, date.

### 3.7 New migration
- None to core tables. Add `items.metadata` usage only. Add `retry` endpoint, no schema change. If you find a schema gap, stop and report before migrating.

---

## 4. Test Plan

### Unit (CI, mock gateway)
- `detect`: one fixture per supported type + an unknown type.
- `extract`: eml fixture → correct headers, body, 2 attachments spawned as child items; vtt fixture → N speaker turns; docx fixture parses.
- `chunk`: 5-message email thread → exactly 5 chunks with quoted history stripped; transcript merges short turns into 300–800 token segments; a 1,100-token clause stays one chunk; section_path populated for docs.
- `storage`: put/get/signed_url round-trip on local backend.
- `classify` deterministic shortcuts (eml → email without a model call).

### Integration (CI, compose services, mock gateway)
- Upload eml via API → poll until `ready` → assert: item row correct, chunks rows = expected, Qdrant point count = chunk count, payload fields correct.
- Upload corrupt pdf fixture → `failed` with stage+reason → `POST retry` re-runs and fails again gracefully (no crash, no duplicate chunks).
- PATCH reclassify document → term_sheet triggers structured extraction (mock) and fields appear in metadata.

### Golden set (offline-deterministic parts in CI; model parts manual)
- Create `tests/golden/` with 12+ synthetic files: 2 term sheets (pdf), 2 CIM-style docs, 3 emails (.eml, one with attachments), 2 transcripts (.vtt, .txt), 1 xlsx, 1 scanned-image pdf, 1 corrupt file.
- CI asserts parsing and chunking outputs against stored expectations.
- `scripts/eval_classification.py`: runs the golden set against the real Tier F model (requires keys, run locally), prints a classification accuracy report. Required for the Exit Gate, not for CI.

### Manual E2E (Exit Gate evidence)
- `scripts/make_demo_set.py` generates 30 mixed synthetic files. Drop all 30 via the UI in one batch. Record: time to all-ready, per-tab counts, misclassification count.

---

## 5. Exit Gate

**Go when ALL true:**
- [ ] 30-file batch: every file visible instantly as processing; 100 percent reach `ready` or `failed` (zero stuck) within 10 minutes; p95 per-item processing < 5 min.
- [ ] Classification accuracy on the golden set ≥ 90 percent (real model run); every misclassification correctable in one click and the correction persists.
- [ ] Term Sheets tab shows structured fields; sub-0.8-confidence fields visibly flagged.
- [ ] Qdrant point count equals `chunks` row count for the test deal (consistency check script).
- [ ] Corrupt file shows reason and Retry works.
- [ ] All CI suites green including new tests.

**Hard no-go conditions (any one blocks Phase 2):**
- An uploaded file produces no `items` row (silent loss).
- Any unhandled exception kills the worker process.
- A term-sheet field below 0.8 confidence renders without a flag.
- Vector/chunk count divergence.

**Report format:** paste the Exit Gate checklist with evidence (timings, accuracy number, screenshots), list every deviation from this spec, then stop.

---

## 6. Non-Goals (do not build)
Entities, links, resolution, backward scan, Neo4j, query/ask page, connectors, scoping, dashboards beyond the database view, auth beyond the stub, SSE status updates.
