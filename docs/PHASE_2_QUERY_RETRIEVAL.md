# PHASE 2 — Query & Retrieval

> Instructions for Claude Code. Read `ALATRIS_PROJECT_CONTEXT.md` and the Phase 1 file first. This is the core value of the product: plain-language questions, cited streamed answers. Build only what is listed. Stop at the Exit Gate and report.

**Goal.** A banker types "What price did each buyer offer?" and gets a correct, streamed answer where every claim carries a clickable citation opening the exact source passage.

---

## 1. Entry Gate

No-go on any unchecked box:
- [ ] Phase 1 Exit Gate fully green, evidence on file.
- [ ] A seeded test deal exists with ≥ 30 processed mixed items including ≥ 3 term sheets, ≥ 2 transcripts, ≥ 10 emails, and ≥ 1 secondary research document that **contradicts** a primary item on one fact (needed for the conflict test).
- [ ] `GATEWAY_MODE=paid` works locally with real keys for routes `answer`, `rerank` (Exit Gate evals run against real models; CI stays on mock).

---

## 2. Build Instructions

### 2.1 Intent classification (`retrieval/intent.py`)
- Gateway route `classify`: question → `{intent: lookup|comparison|timeline|synthesis, entity_mentions: [str], sub_type_hint: str|null, date_range: {from,to}|null}`.
- Phase 2 entity handling: resolve `entity_mentions` against `entity_aliases` by case-insensitive text match only (the graph arrives in Phase 3). Unmatched mentions become plain keyword boosts.

### 2.2 Hybrid retrieval (`retrieval/search.py`)
- Vector leg: Qdrant query, filter `deal_ids contains deal_id`, optional filters from intent (`sub_type`, `data_layer`, `item_ts` range, `entity_ids` when resolved), top 30.
- Structured leg by intent: `comparison` + term-sheet hint → ALL term-sheet items for the deal (their structured metadata becomes context blocks directly); `timeline` → items ordered by `item_ts` in range; `lookup/synthesis` → vector leg only plus a keyword ILIKE pass on `content_text` for quoted strings and numbers in the question.
- Merge and dedupe by chunk id; keep provenance of which leg produced each candidate (logged).

### 2.3 Reranking (`retrieval/rerank.py`)
- Gateway route `rerank`: question + candidate texts → scores. Implementation at launch: LLM-as-reranker on Tier F (batched, score 0–10 per candidate). Config-swappable to Cohere Rerank later without code change.
- Keep top 8–10 after rerank. Log pre/post ordering for eval.

### 2.4 Context assembly (`retrieval/context.py`)
- Each block: `[chunk:<id>] | <item title or subject> | <item_ts> | data_layer=<primary|secondary> | section: <section_path>` then the text. Term-sheet structured metadata renders as a labelled block per term sheet.
- Known-gaps block: Phase 2 minimal version = items with `status='failed'` in the deal ("1 document failed processing and is not searchable"). Calendar gaps arrive in Phase 4.
- Hard token budget (config, default 12k): trim lowest-ranked blocks first, never truncate mid-block.

### 2.5 Answer generation (`retrieval/answer.py`)
- Gateway route `answer`, streaming. System prompt exactly per the LLD skeleton: answer only from context; cite every factual claim as `[chunk:<id>]`; primary beats secondary and conflicts are stated; known gaps stated; compare, never recommend; say plainly when the context cannot answer.
- Post-stream validation pass (server side): parse citation markers; verify every cited chunk id exists in the supplied context; count factual sentences without citations. Attach `{uncited_claims, invalid_citations}` to the done event and the query log. These are eval signals and Exit Gate metrics.

### 2.6 SSE endpoint and query log
- `POST /v1/deals/{id}/query` body `{question}`. SSE events: `token {text}`, `citation {chunk_id, item_id}` (emitted when a marker completes), `done {latency_ms, first_token_ms, retrieval_ms, usage, uncited_claims, invalid_citations}`, `error {problem}`.
- New migration: `query_log` table — id, deal_id, question, intent, latency_ms, first_token_ms, retrieval_ms, uncited_claims int, invalid_citations int, created_at. No answer text stored (privacy default).
- `GET /v1/chunks/{id}` → chunk text, neighbors (prev/next chunk), item meta, file URL. Powers the citation panel.

### 2.7 Frontend `/deals/[id]/ask`
- Chat layout: question input, streamed answer rendering markers as inline citation chips numbered per source item.
- Clicking a chip opens a right panel: source item title, date, data_layer badge, the chunk highlighted with prev/next context, "open file" link.
- Per-answer footer: latency, sources count. Conversation history kept client-side only this phase.
- Empty/edge states: no-answer responses render distinctly (no fake confidence), errors show retry.

---

## 3. Test Plan

### Unit (CI, mock)
- Citation parser: extracts markers, rejects malformed, maps to context ids.
- Context assembler: ordering, budget trimming never splits a block, gap block included when a failed item exists.
- Intent classifier mock mapping; alias text-match resolution.
- SSE protocol: event framing and done payload shape.

### Integration (CI, mock gateway with canned cited answer)
- Seeded mini-deal → query → stream completes → done event has `invalid_citations=0` → `GET /v1/chunks/{id}` for an emitted citation returns the chunk.
- query_log row written with stage timings.

### Eval harness (real models, local, required for Exit Gate)
- `tests/golden/questions.yaml`: ≥ 15 questions across all four intents with expected source item ids (not exact wording). Must include: per-buyer price lookup, term-sheet comparison on earnout and escrow, a timeline question, a call-summary synthesis, the **conflict question** (secondary says one number, primary transcript says another), and an **unanswerable** question.
- `scripts/eval_answers.py`: runs the set, checks (a) cited item ids ⊇ expected sources, (b) `invalid_citations=0`, (c) `uncited_claims=0`, (d) conflict answer contains the primary value and an explicit conflict statement, (e) unanswerable returns a clear cannot-answer with zero citations fabricated. Prints a per-question pass table and latency percentiles. Human spot-grades correctness of the actual numbers.

### Latency (local, real models)
- 20-run sample on the seeded deal: report p50/p95 first-token and retrieval stage. Targets: retrieval ≤ 800 ms, first token p50 ≤ 1.5 s, p95 ≤ 3 s.

---

## 4. Exit Gate

**Go when ALL true:**
- [ ] Eval harness: ≥ 90 percent of golden questions fully correct on human grade with correct citations.
- [ ] `uncited_claims = 0` and `invalid_citations = 0` across the entire eval run.
- [ ] Conflict question answered from primary with the conflict explicitly flagged.
- [ ] Unanswerable question answered with a plain cannot-answer, no fabricated content.
- [ ] Latency targets met (numbers recorded).
- [ ] Citation chips open the exact passage; file link works.
- [ ] CI green including new suites.

**Hard no-go conditions:**
- Any fabricated citation (marker pointing to a chunk not in context) anywhere in the eval run.
- Any answer containing a recommendation ("you should choose / the best option is").
- Any factual claim without a citation in the eval run.
- A wrong number presented confidently on a price/term question.

**Report format:** eval table, latency numbers, screenshots of a cited answer and the citation panel, deviations list. Stop.

---

## 5. Non-Goals
Entity graph retrieval (Phase 3), answer persistence/sharing, multi-turn memory, dashboards, reranker vendor swap, connectors.
