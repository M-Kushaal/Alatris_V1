# PHASE 3 — Intelligence Layer (Entity Graph)

> Instructions for Claude Code. Read `ALATRIS_PROJECT_CONTEXT.md`, then this file. The differentiator phase: the system connects the dots automatically, including retroactively. Build only what is listed. Stop at the Exit Gate and report.

**Goal.** Entities are extracted from every item, resolved with confidence, linked bidirectionally (new items link to known entities; new entities retro-link to old items), the graph syncs to Neo4j, and humans review the uncertain middle. The dinner-transcript test passes automatically.

---

## 1. Entry Gate

No-go on any unchecked box:
- [ ] Phase 2 Exit Gate green, evidence on file. (Phase 3 may run in parallel with Phase 4 only AFTER this gate.)
- [ ] Golden entity set prepared: ≥ 20 synthetic items (emails, transcripts, docs) with hand-labelled entity references, including ≥ 3 vague references resolvable only with later context (the dinner pattern).
- [ ] Neo4j available: local docker compose profile `intelligence`, plus an AuraDB Free instance for staging. `NEO4J_ENABLED` flag wired in config.

---

## 2. Build Instructions

### 2.1 Reference extraction (`intelligence/extract_refs.py`)
- **Deterministic email pass first, zero model calls:** from/to/cc headers → person references (display name + address) and company references (domain, excluding free-mail domains list: gmail, outlook, yahoo, etc.). Free-mail addresses yield a person reference only.
- **Model pass:** gateway route `extract`, schema per the LLD prompt skeleton: `references[] {raw_text, inferred_name, entity_type, attributes{role, company, sector, geography, email}, relationship, quote_context}`. Exhaustive, including indirect references ("their CFO", "the Nordic fund we met in Oslo").
- Store ALL references under `items.metadata.unresolved_refs[]` with a stable `ref_index`. Embed each reference (`raw_text + attributes + quote_context`) via route `embed` and upsert to a **second Qdrant collection `refs`** with payload `{item_id, ref_index, entity_type, deal_ids}`. This collection is what backward scans search; never re-read documents.

### 2.2 Resolution (`intelligence/resolve.py`)
- Candidate retrieval per reference: (a) `entity_aliases` case-insensitive match on name/email/domain, (b) embedding similarity against existing entity profiles (embed entity name + key metadata once, cache in `entities.metadata.embedding_ref`). Top 5 candidates.
- Gateway route `resolve` (batch references per item in one call where possible): per reference `{match: entity_id|null, confidence, reasoning}`. Prompt instructs: prefer null over a forced match.
- **Confidence routing (hard thresholds, config but defaults fixed):** confidence > 0.85 → create link `review_status='auto'`; 0.5–0.85 → create link `review_status='pending_review'`; < 0.5 → no link, reference stays unresolved.
- No match + rich attributes (name plus at least one of company/role/email) → create entity `status='provisional'` and link at the resolver's confidence. Sparse references stay unresolved.
- Link types from relationship: author → `sent_by`; recipient → `sent_to`; mentions/discusses → `mentions`. Deal association: items arriving via a deal's upload or (later) subscription get `belongs_to_deal` at confidence 1.0; secondary research gets `research_for`.
- Alias learning: every confirmed resolution appends new alias rows (the email address, the raw_text form if novel).

### 2.3 Backward scan (`workers/tasks/backward_scan.py`)
- Trigger: any entity creation or confirmation, and any new alias added.
- Embed the entity (name + aliases + metadata), search Qdrant `refs` collection (same workspace, top 20, score floor), gateway route `resolve` as a lightweight confirm per candidate, create retroactive links per the same thresholds, mark matched refs as resolved (`resolved_entity_id`, remove from active refs payload via Qdrant payload update).
- Debounce: one scan per entity per 10 minutes (Redis key) so alias bursts don't stampede.

### 2.4 Entity merge suggestions
- New migration: `merge_suggestions` — id, entity_a, entity_b, score, evidence JSONB, status (pending/accepted/rejected), created_at.
- Detector (runs inside resolution and nightly): same entity_type AND (alias overlap, or name similarity ≥ 0.9 with compatible attributes, or same email domain + same person name).
- **Never auto-merge.** Accept endpoint: repoint all `item_entity_links`, `deal_participants`, aliases from loser to winner inside one transaction; delete loser; enqueue Neo4j reconcile for both ids; write audit row. Reject remembers the pair (no re-suggest).

### 2.5 Deal-object updates (`intelligence/deal_object.py`)
- Term sheet ready → upsert buyer into `deal.metadata.active_buyers[] {entity_id, status:'term_sheet_received', last_contact}`. Email linked to a buyer updates `last_contact`. Stage remains manually edited (PATCH /v1/deals/{id}); the system records `metadata.suggested_stage` only.

### 2.6 Neo4j sync (`intelligence/graph_sync.py`)
- Driver module behind `NEO4J_ENABLED`. Write-behind tasks: `sync_entity(entity_id)` (MERGE node by pg_id), `sync_link(link_id)` (MERGE relationship; aggregate item-level links into entity-to-entity edges per the LLD model: WORKS_AT, BUYER_IN{status}, PARTICIPANT_IN, CO_OCCURS{weight increments, last_seen}).
- Nightly `reconcile_graph` (beat): compare node/edge counts vs PostgreSQL-derived expectations; rebuild drifted entities; log a drift report. Manual full-rebuild command: `python -m alatris.intelligence.graph_sync --rebuild`.
- Failure stance: Neo4j down degrades silently (tasks retry/park); nothing user-facing breaks; PostgreSQL remains truth.

### 2.7 Retrieval upgrade
- `retrieval/intent.py` entity resolution now goes through aliases + the entities table (not just text match); resolved ids flow into Qdrant `entity_ids` filters and into a Neo4j context lookup (1-hop neighbours of mentioned entities appended to context as a compact facts block: "Rajesh Kumar works at Apex Capital; Apex Capital is a buyer in Project Falcon, status term_sheet_received").

### 2.8 API and UI
- `GET /v1/review-queue?deal_id=` → pending links with item snippet, reference quote_context, candidate entity, confidence. `POST /v1/links/{id}/confirm|reject` (confirm → review_status confirmed + alias learning + backward-scan debounce-trigger; reject → rejected, reference back to unresolved).
- `GET /v1/merge-suggestions`, `POST /v1/merge-suggestions/{id}/accept|reject`.
- `GET /v1/entities/{id}` (profile + aliases + linked deal participation), `GET /v1/entities/{id}/items` (paginated, all types).
- UI: `/review` page (two sections: pending links table with one-click confirm/reject and inline context; merge suggestions cards with side-by-side entity profiles). Entity drawer opening from any entity chip in the database view and ask page: profile, aliases, linked items list.
- Database view: party column now renders resolved entity chips.

---

## 3. Test Plan

### Unit (CI, mock)
- Header pass: eml from `rajesh.kumar@apexcap.com` to two recipients → exactly the expected person/company references, free-mail domain yields no company.
- Routing thresholds: stub resolutions at 0.9 / 0.7 / 0.3 land in auto / pending_review / unresolved.
- Merge accept transaction: links, participants, aliases repointed; loser gone; zero orphan links (FK scan assertion).
- CO_OCCURS weight increments on repeated co-occurrence (mocked driver).

### Integration (CI, compose with Neo4j profile, mock gateway)
- **The dinner-transcript test, automated:** ingest transcript fixture with the vague "Rajesh, PE investor, Nordic IT" reference (mock resolve returns null) → assert unresolved ref stored in `refs` collection → ingest term-sheet email from `rajesh.kumar@apexcap.com` (mock resolve creates the entity) → backward_scan runs → assert retroactive `mentions` link from the transcript to Rajesh Kumar with confidence in [0.5, 1.0] and the ref marked resolved.
- Review round-trip: pending link confirm → status confirmed, alias added; reject → unresolved again.
- Neo4j reconcile: delete a node directly in Neo4j → reconcile restores it.
- Graph query: 2-hop "companies sharing a person with Apex Capital" returns the seeded expectation.

### Eval (real models, local, required for Exit Gate)
- `scripts/eval_entities.py` on the golden entity set: reference-level precision and recall against labels; resolution accuracy on the labelled resolvable subset; prints per-item diffs.

---

## 4. Exit Gate

**Go when ALL true:**
- [ ] Automated dinner-transcript test green in CI.
- [ ] Golden set: extraction **precision ≥ 0.90** (false links destroy trust; precision outranks recall) and recall ≥ 0.75; resolution accuracy ≥ 0.85 on resolvable references.
- [ ] Review queue round-trip works end to end in the UI; confirmed links teach aliases.
- [ ] Zero auto-links below 0.85 in the entire eval run (query the links table to prove it).
- [ ] Zero auto-merges anywhere (suggestions only).
- [ ] "Show everything related to Apex Capital" (entity items endpoint) returns emails, transcripts, and documents.
- [ ] Neo4j 2-hop query correct; reconcile restores induced drift; system runs unharmed with Neo4j stopped.
- [ ] Phase 2 eval harness re-run still fully green (no retrieval regression).

**Hard no-go conditions:**
- Any auto-created link with confidence < 0.85.
- Any automatic merge.
- Orphaned links or participants after a merge accept.
- Backward scan re-reading item content (it may only touch the `refs` collection).
- Neo4j outage breaking any user-facing path.

**Report format:** eval metrics, the links-table threshold proof query output, dinner-test CI link, screenshots of review queue and entity drawer, deviations. Stop.

---

## 5. Non-Goals
Connectors and scoping (Phase 4 owns them), dashboards, network graph UI (Phase 5), automatic stage transitions, cross-deal entity intelligence.
