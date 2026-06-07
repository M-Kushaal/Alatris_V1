# PHASE 4 — Auto-Ingest & Scoping (Microsoft First, Then Google)

> Instructions for Claude Code. Read `ALATRIS_PROJECT_CONTEXT.md`, then this file. This phase makes data flow in with no manual effort while keeping the compliance sentence true: *"Nothing enters Alatris unless a banker explicitly flags it, and then only that conversation and its recognised participants."* Build only what is listed. Stop at the Exit Gate and report.

**Goal.** One BCC captures a thread forever, including future buyer replies that never touch the ingest address. Participants propagate scope. Backfill populates a deal in one session. The suggestion queue catches strays without storing their content.

---

## 1. Entry Gate

No-go on any unchecked box:
- [ ] Phase 2 Exit Gate green (hard requirement). Phase 3 may still be in flight in parallel, but Phase 4's own Exit Gate cannot pass until Phase 3 is green, because synced items must flow through intelligence.
- [ ] A Microsoft 365 developer tenant exists with two test mailboxes (banker + counterparty) and Teams enabled; a Gmail test account exists. App registrations created (client ids/secrets in env).
- [ ] An inbound email provider is chosen and configured to POST raw MIME to a public webhook (any provider; the handler is provider-agnostic). A `deals.<domain>` subdomain with MX records exists.
- [ ] Token-encryption key (`TOKEN_ENC_KEY`, Fernet) present in env; distinct from JWT secret.

---

## 2. Build Instructions

### 2.1 New migrations
- `connections` — id, workspace_id, provider (msgraph/google), account_email, encrypted_tokens (BYTEA, Fernet), scopes, status (active/expired/revoked), created_at, updated_at.
- `coverage_gaps` — id, deal_id, kind (meeting_no_transcript/thread_silent), ref JSONB (calendar event id, subject, datetime), detected_at, resolved_at nullable.
- `audit_log` — id, workspace_id, actor, action, target_type, target_id, detail JSONB, created_at. Append-only (no UPDATE/DELETE in code). Write on: scope changes, suggestion accept/reject, connection create/revoke, exports.
- `ingest_addresses` — deal_id, address (UNIQUE), created_at. Generated at deal creation (slugified codename + random suffix).
- `metrics_daily` — date, metric, value (adoption instrumentation).

### 2.2 OAuth and token handling
- `POST /v1/auth/{ms|google}/start` → provider consent URL (state = signed nonce). `GET /v1/auth/{ms|google}/callback` → exchange, encrypt tokens with Fernet, store `connections` row.
- Scopes. Microsoft: `offline_access Mail.Read Files.Read.All Calendars.Read OnlineMeetingTranscript.Read.All`. Google: `gmail.readonly drive.readonly calendar.readonly`.
- Refresh-on-demand with a single-flight lock per connection (Redis); revoked/expired → connection status flips, sync pauses, UI banner.
- Quarterly rotation task: re-encrypt all tokens under a new key (key versioning in the ciphertext prefix).

### 2.3 Ingest mailbox (`connectors/ingest_mailbox/`)
- `POST /v1/webhooks/ingest-mail`: verify provider signature if offered; ALWAYS verify DKIM/SPF results from headers AND that the envelope sender is a mailbox belonging to a registered `connections` account (otherwise 403 + audit row). Idempotency by Message-ID.
- Parse MIME: Message-ID, In-Reply-To, References, To (extract the deal ingest address → deal_id), From, Subject, body, attachments.
- Store a **provisional** item (`source='ingest_mailbox'`, `source_ref=Message-ID`) so the UI shows it instantly, then enqueue `subscribe_conversation(deal_id, provider_hint, message_id, mailbox)`.
- **Forward handling:** a forwarded single email (no References chain into a firm thread) ingests as a one-off item linked to the deal; no subscription created.

### 2.4 Microsoft Graph connector (`connectors/msgraph/`)
- **Thread resolve:** find the message by `internetMessageId` in the connected mailbox → `conversationId` → write `conversation_subscriptions` (provider=msgraph, mailbox, conversation_ref, subscribed_via=bcc).
- **Thread fetch:** list all messages in the conversation; each becomes an item (`source='msgraph'`, `source_ref=message id`); attachments become child items; the provisional ingest-mailbox copy is deleted once its Message-ID match arrives (canonical wins; dedup by Message-ID).
- **Change notifications:** one Graph subscription per connected mailbox on the messages resource, notification URL `POST /v1/webhooks/msgraph` (validationToken handshake; verify `clientState` secret). On notification: fetch the message; if its conversationId matches a subscription → ingest; else → routing per 2.6.
- **Delta reconciliation:** beat task `sync_msgraph(mailbox)` every 10 min using stored delta tokens; webhooks are an accelerant, delta is the source of truth for completeness.
- **Subscription renewal:** beat task daily; Graph mail subscriptions expire in roughly 3 days; renew at half-life; alert on renewal failure.
- **Teams transcripts:** beat task scans for new meeting transcripts the account can read (OneDrive Recordings folder and/or onlineMeetings transcript listing); each becomes a transcript item; meeting subject + attendees matched against deal participants → auto-link `belongs_to_deal` when ≥ 2 participants match a deal, else suggestion.
- **SharePoint/OneDrive folders:** deal setup registers folder(s); drive delta per folder ingests new and changed files.

### 2.5 Google connector (`connectors/google/`)
- Thread resolve via Gmail search `rfc822msgid:` → threadId → subscription. Thread fetch via `threads.get`.
- Sync: `users.history.list` poll (beat, 2–5 min) from stored historyId; on expiry fall back to bounded full resync. Same routing as Graph.
- Meet transcripts: Drive poll on the Meet Recordings folder. Drive deal folders: changes poll.

### 2.6 Scoping logic (`scoping/`)
Routing for every synced message NOT on a subscribed conversation, in order:
1. **Participant propagation:** sender or any recipient ∈ `deal_participants` for some deal → per that participant's `policy`: `auto_ingest` → ingest + create a subscription for the new conversation (subscribed_via=participant); `suggest` → suggestion row.
2. **Suggestion classifier:** metadata only (sender, subject, attachment names and count; NEVER the body) through gateway route `classify` against active deal codenames and deal shapes → match → suggestion row with `preview` = {sender, subject, date} ONLY.
3. Otherwise: drop. Nothing persisted, nothing logged beyond a counter.

- On every thread ingest: upsert all thread participants into `deal_participants` (default policy from firm setting `SCOPING_DEFAULT_POLICY=suggest`); link to person entities via the Phase 3 header pass.
- Suggestion accept: fetch thread, subscribe (subscribed_via=suggestion), ingest. Reject: status=rejected, conversation remembered (no re-suggest). Both audited.

### 2.7 Backfill (onboarding wizard)
- Flow per connection: (1) pick deal; (2) pick SharePoint/Drive folder(s); (3) suggested historical threads: search the mailbox by deal codename + any known participant addresses, present a sender/subject/date list with bulk checkboxes; confirm → subscriptions + thread fetches; (4) calendar pass: past events whose attendees overlap deal participants; events with no matching transcript item → `coverage_gaps` rows; (5) progress screen driven by SSE `GET /v1/deals/{id}/backfill/events` (counts per stage), ending in a summary.
- Backfill tasks are chunked (per thread, per folder page), resumable, idempotent.

### 2.8 Sync status, scope screen, instrumentation
- `GET /v1/sync/status` → per connection: last sync, cursor age, counts, subscription expiry. UI: deal-home indicator (green dot, "Synced N min ago · X items"; warning state at ≥ 30 min stale).
- `/deals/[id]/scope` UI (the compliance screen): active subscriptions table (how subscribed, when, message count), participants with per-row policy toggle, pending suggestions with accept/reject, audit log view. Every mutation audited.
- Adoption metrics: `GET /v1/metrics/adoption` → thread-subscription rate and suggestion accept rate, computed nightly into `metrics_daily`.
- Known-gaps wiring: `coverage_gaps` now feed the Phase 2 answer context gaps block ("a 40-minute call on May 28 has no transcript attached").

---

## 3. Test Plan

### Unit (CI)
- MIME parser: BCC copy fixture → correct identifiers; forwarded-mail fixture → one-off path.
- Webhook security: missing or invalid clientState → 401; unregistered envelope sender → 403 + audit row; Message-ID replay → single item.
- Routing matrix: participant policy auto vs suggest vs unknown sender vs codename match → exact expected outcome for each cell.
- Fernet round-trip; ciphertext key-version prefix honoured; DB rows are not plaintext (regex scan test).

### Integration (CI, mocked Graph/Gmail via respx fixtures)
- **Flow A end to end:** BCC MIME → provisional item → subscribe_conversation → mocked conversation of 4 messages fetched → 4 canonical items + provisional deleted → participants registered → simulated change notification for message 5 → item 5 ingested.
- Unsubscribed stranger message with codename → suggestion row → assert `items` contains NO row for it and `preview` has no body → accept → thread fetched and ingested.
- Delta reconciliation catches a message the webhook "missed".
- Subscription renewal task renews an expiring fixture; failure path raises the alert metric.

### Live sandbox checklist (manual, required for Exit Gate; real tenant + Gmail)
1. Connect both accounts; tokens stored encrypted (DB inspect).
2. From the banker mailbox, send to the counterparty with BCC to the deal address → full thread (seed 3 prior messages first) appears, correctly classified.
3. Counterparty replies normally (no ingest address) → reply visible in Alatris within 5 minutes.
4. Counterparty starts a brand-new thread → handled per policy in BOTH modes (toggle the policy and repeat).
5. A stranger account sends an email containing the codename → suggestion appears with preview only; DB shows no content; accept ingests the thread.
6. Hold a 2-person Teams meeting with transcription on → transcript item appears and links to the deal.
7. Drop a file into the registered SharePoint folder → item appears.
8. Run the wizard on a mailbox pre-seeded with 10 historical threads → populated in one session; a calendar event without a transcript shows as a coverage gap.
9. Stop the worker for 35 minutes → staleness warning shows; restart → reconciliation closes the gap.
10. Repeat steps 2–5 on the Gmail account.

---

## 4. Exit Gate

**Go when ALL true:**
- [ ] Entire live sandbox checklist passes on Microsoft AND Google, evidence recorded (timestamps, screenshots).
- [ ] CI integration suite green, including the no-content-before-accept assertion.
- [ ] Dedup proof: a message arriving via both the BCC copy and Graph yields exactly one canonical item (DB query evidence).
- [ ] Coverage gaps appear in answer context (ask a question spanning the gap date; the gap is stated).
- [ ] Phase 1–3 suites and the Phase 2 eval harness re-run green on synced (not uploaded) data.
- [ ] Audit log captures every scope mutation performed during the live test.

**Hard no-go conditions (security-critical):**
- ANY persistence of message content that was never explicitly scoped (the suggestion path storing a body is an automatic phase failure).
- OAuth tokens readable in plaintext anywhere (DB, logs, traces).
- An unverified webhook request mutating state.
- The provisional/canonical dedup producing duplicates or losing the canonical.
- Buyer replies requiring any manual action to be captured.

**Report format:** live checklist with timestamps, security assertion outputs, adoption metrics snapshot, deviations list. Stop.

---

## 5. Non-Goals
Zoom, on-premise Exchange (EWS), the nudge feature ("you have exchanged 6 emails outside any deal"; instrument only this phase), dashboards (Phase 5), write access to any mailbox or drive (read-only everywhere, forever in v1).
