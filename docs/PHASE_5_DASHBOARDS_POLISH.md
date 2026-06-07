# PHASE 5 — Dashboards & Polish (Demo-Ready)

> Instructions for Claude Code. Read `ALATRIS_PROJECT_CONTEXT.md`, then this file. The output of this phase is a product that can sit in front of a PE or IB partner. Build only what is listed. Stop at the Exit Gate and report.

**Goal.** A partner opens a deal and immediately sees a live buyer pipeline, a term-sheet comparison matrix, and a communication timeline, all loading in under two seconds. The relationship graph renders. Onboarding takes a new deal from zero to populated in under an hour. Nothing looks or feels unfinished.

---

## 1. Entry Gate

No-go on any unchecked box:
- [ ] Phases 1 through 4 Exit Gates all green, evidence on file.
- [ ] At least one fully loaded deal exists via the Phase 4 pipeline (real design-partner data, or the realistic synthetic deal from the demo-set generator extended to 150+ items including 4+ term sheets, 5+ transcripts, 60+ emails across 8+ buyer companies).
- [ ] The demo script (Section 4) is written down and agreed before building, so polish targets the demo path first.

---

## 2. Build Instructions

### 2.1 Precomputed view tables (not on-request computation)
New migration: three summary tables, refreshed by a debounced worker task, never computed in the request path.
- `view_buyer_pipeline` — deal_id, buyer_entity_id, buyer_name, status (derived: approached / nda_signed / cim_sent / ioi_received / term_sheet_received / declined / silent), last_contact_at, latest_item_id, latest_snippet (first 200 chars of the most recent linked communication), items_count. Status derivation rules: from deal.metadata.active_buyers plus link evidence (a term-sheet item linked to the buyer → term_sheet_received; explicit decline classification → declined; no communication in 14 days → silent flag overlays the current status).
- `view_termsheet_matrix` — deal_id, item_id, buyer_name, then one column per structured field (price_low, price_high, currency, structure, consideration_mix, earnout_terms, escrow_pct, escrow_months, exclusivity_days, timeline_to_close, governing_law), plus flagged_fields JSONB (every field whose extraction confidence < 0.8).
- `view_timeline` — deal_id, item_id, item_ts, item_type, sub_type, title, buyer_entity_id nullable, snippet.
- `refresh_views(deal_id)` task: debounced 30 seconds per deal (Redis key); triggered by every item reaching `ready` and every link mutation; full rebuild per deal (cheap at v1 scale); also a nightly full pass.

### 2.2 View endpoints and pages
- `GET /v1/deals/{id}/views/pipeline | termsheets | timeline` — read the summary tables only; pagination on timeline; server timing header so latency is measurable.
- `/deals/[id]/pipeline`: table of buyers, status badges in the brand palette, silent-flag indicator (orange dot + days), last-contact column, row click → buyer entity drawer (Phase 3) filtered to this deal.
- `/deals/[id]/termsheets`: the comparison matrix; term sheets as columns, fields as rows; per-row best/worst shading is NOT a recommendation, it is a min/max highlight with a neutral legend; flagged fields render with the orange flag and a tooltip "extracted with low confidence, verify against source"; every cell links to its source_quote passage (citation panel reuse).
- `/deals/[id]/timeline`: chronological list, buyer filter chips, type filter, infinite scroll; coverage gaps from Phase 4 render inline as gap markers ("Meeting on May 28, no transcript").
- Deal home upgrade: the four stat cards remain; add the pipeline mini-summary (counts per status) and the most recent timeline entries; everything links into the full views.

### 2.3 "Here's what we found" first-load summary
- Generated once when a backfill completes (worker task, gateway route `answer` over the deal's own data with the standard citation rules): buyers identified with counts, term sheets received and a one-line comparison teaser, communication volume, detected coverage gaps. Stored in `deal.metadata.onboarding_summary`; rendered as a dismissible card on deal home. Regenerate button available.

### 2.4 Network graph
- `GET /v1/deals/{id}/graph` → nodes and edges from Neo4j scoped to the deal's entities plus 1-hop neighbours; caps: 150 nodes, 400 edges, server-side trimmed by CO_OCCURS weight; response shape ready for Cytoscape.
- `/deals/[id]/graph`: Cytoscape.js render; node color by entity type (purple person, purple-dark company, orange deal); edge thickness by weight; click → entity drawer; physics layout frozen after settle; an empty-graph state that does not look broken.
- If Neo4j is down: the page shows a clear degraded state ("relationship view temporarily unavailable"); nothing else on the product breaks.

### 2.5 Audit, scope screen completion, and exports
- Scope screen gets the audit log tab (filterable by action, paginated).
- `GET /v1/deals/{id}/export` → zip of: items index CSV, term-sheet matrix CSV, timeline CSV. Every export writes an audit row. (Raw-file export deferred; index only.)

### 2.6 UX hardening pass (whole product)
- Empty states for every page (no data, no deal, Neo4j off, sync paused) with one helpful action each.
- Loading skeletons on all tables and the graph; no layout shift on load.
- Error toasts with retry on every mutation; optimistic updates verified to roll back on failure.
- Keyboard: table row focus and enter-to-open; dialog escape; query input submit on Enter, newline on Shift+Enter.
- The processing badge, flags, and status colors audited against the palette tokens (no raw hex in components).
- Responsive check: usable, not optimized, at 768 px width; nothing overflows.
- Console hygiene: zero errors and zero React key warnings across the demo path.

### 2.7 Performance pass
- Dashboard endpoints p95 < 2 s measured server-side over 50 requests on the loaded deal; if any view misses, the fix is in the refresh task or an index, never client-side caching tricks.
- Re-verify Phase 2 latency targets on the loaded deal (more data must not regress first-token).
- Lighthouse on /deals, /database, /ask, /pipeline: performance ≥ 85, accessibility ≥ 90.

---

## 3. Test Plan

### Unit (CI)
- Pipeline status derivation: a fixture matrix of link/evidence combinations → exact expected status per rule, including the silent overlay at 14 days.
- Matrix flag propagation: a sub-0.8 field always lands in flagged_fields.
- Refresh debounce: three triggers in 10 seconds → one rebuild.

### Integration (CI)
- Item reaching ready triggers refresh; view rows reflect the new item within the debounce window.
- Export zip contains the three CSVs with correct row counts; audit row written.
- Graph endpoint respects caps and returns the degraded payload with Neo4j stopped.

### Regression (required for Exit Gate)
- Full re-run of every prior phase suite plus the Phase 2 eval harness on the loaded deal. Any regression blocks the gate.

### The demo script (manual, the core Exit Gate artifact)
Write `docs/DEMO_SCRIPT.md` and execute it end to end, twice in a row, without touching code between runs:
1. Create a new deal; show the ingest address.
2. Connect Microsoft; run the onboarding wizard on the prepared mailbox; watch backfill progress; land on the "here's what we found" summary. (Timer running: must complete inside 60 minutes including waiting.)
3. Open the database view; show tabs, badges, an item drawer with a flagged term-sheet field and its source quote.
4. Ask the five golden demo questions (price per buyer, term-sheet comparison, what did X say about Y on the call, which buyers have gone silent, the conflict question); every answer streamed, cited, correct; open one citation to the exact passage.
5. Open pipeline, term sheets, timeline; each loads instantly; point out a coverage gap on the timeline.
6. Open the graph; click through to an entity.
7. Open the scope screen; show subscriptions, a policy toggle, the audit trail. Speak the compliance sentence over it.
8. BCC a live email during the demo; show it arriving with the sync indicator ticking.

---

## 4. Exit Gate

**Go when ALL true:**
- [ ] The demo script executes flawlessly twice consecutively; timings recorded; onboarding under 60 minutes.
- [ ] All three dashboards p95 < 2 s on the loaded deal (numbers recorded).
- [ ] Five golden demo questions: streamed, cited, correct, zero uncited claims, zero invalid citations.
- [ ] Graph renders within caps; degraded state verified with Neo4j stopped.
- [ ] Full regression green: every prior suite plus the eval harness.
- [ ] Zero console errors across the demo path; Lighthouse thresholds met.
- [ ] Export works and audits.

**Hard no-go conditions:**
- Any dashboard computing on request and exceeding 2 s.
- Any min/max shading or copy that reads as a recommendation.
- A flagged (low-confidence) term-sheet value rendered without its flag anywhere it appears.
- Any demo question producing an uncited or fabricated claim.
- A crash or unhandled error state anywhere on the demo path.

**Report format:** demo run video or timestamped log, latency tables, Lighthouse scores, regression summary, deviations. Stop. The product is now demo-ready for design partners; further work is a new planning cycle, not a phase.

---

## 5. Non-Goals
Multi-tenant onboarding, SOC 2 work, the nudge feature, workflow automation, mobile optimization, write access to anything, cross-deal intelligence, answer persistence and sharing.
