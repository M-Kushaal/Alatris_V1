// Typed API client for the Alatris backend.
// Matches the Phase 0 API contract exactly.

export type MandateType = "sell_side" | "buy_side";

export interface DealOut {
  id: string;
  codename: string;
  mandate_type: MandateType;
  stage: string;
  ingest_address: string;
  item_count: number;
  last_activity_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface DealCreate {
  codename: string;
  mandate_type: MandateType;
}

export interface DealList {
  deals: DealOut[];
}

// RFC 7807 problem+json error body.
export interface ProblemDetail {
  type: string;
  title: string;
  status: number;
  detail?: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly problem?: ProblemDetail;

  constructor(message: string, status: number, problem?: ProblemDetail) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.problem = problem;
  }
}

export const API_URL: string =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// --- Auth (single-tenant session token) ------------------------------------

const TOKEN_KEY = "alatris_token";

export function getToken(): string | null {
  return typeof window === "undefined" ? null : window.localStorage.getItem(TOKEN_KEY);
}

function setToken(token: string): void {
  if (typeof window !== "undefined") window.localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  if (typeof window !== "undefined") window.localStorage.removeItem(TOKEN_KEY);
}

function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

// Append the token to a URL the browser navigates to directly (raw-file view,
// export download), where an Authorization header can't be attached.
function withToken(url: string): string {
  const token = getToken();
  if (!token) return url;
  return `${url}${url.includes("?") ? "&" : "?"}token=${encodeURIComponent(token)}`;
}

function onUnauthorized(): void {
  clearToken();
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event("alatris:unauthorized"));
  }
}

// Exchange the session password for a token. An empty password works in local dev
// (APP_PASSWORD unset); a deploy requires the configured password.
export async function login(password: string): Promise<void> {
  const res = await fetch(`${API_URL}/v1/auth/session`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
    cache: "no-store",
  });
  if (!res.ok) throw new ApiError("Invalid session password", res.status);
  const data = (await res.json()) as { token: string };
  setToken(data.token);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });

  if (res.status === 401) {
    onUnauthorized();
  }
  if (!res.ok) {
    let problem: ProblemDetail | undefined;
    try {
      problem = (await res.json()) as ProblemDetail;
    } catch {
      problem = undefined;
    }
    const message = problem?.title ?? `Request failed with status ${res.status}`;
    throw new ApiError(message, res.status, problem);
  }

  // 204 No Content guard.
  if (res.status === 204) {
    return undefined as T;
  }

  return (await res.json()) as T;
}

export async function listDeals(): Promise<DealOut[]> {
  const data = await request<DealList>("/v1/deals");
  return data.deals;
}

export async function getDeal(id: string): Promise<DealOut> {
  return request<DealOut>(`/v1/deals/${encodeURIComponent(id)}`);
}

export async function createDeal(body: DealCreate): Promise<DealOut> {
  return request<DealOut>("/v1/deals", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

// --- Items -----------------------------------------------------------------

export type ItemType = "email" | "document" | "transcript";
export type SubType =
  | "term_sheet"
  | "cim"
  | "teaser"
  | "nda"
  | "ioi"
  | "loi"
  | "model"
  | "research";
export type DataLayer = "primary" | "secondary";
export type ItemStatus = "processing" | "ready" | "failed";

export interface ItemOut {
  id: string;
  deal_id: string | null;
  item_type: ItemType;
  sub_type: SubType | null;
  data_layer: DataLayer;
  source: string;
  source_ref: string | null;
  file_name: string | null;
  status: ItemStatus;
  chunk_count: number;
  extracted_fields: Record<string, unknown>;
  termsheet: Record<string, TermSheetField>;
  classification_uncertain: boolean;
  pipeline_stage: string | null;
  failure: { stage: string; reason: string } | null;
  parties: ItemParty[];
  created_at: string;
  updated_at: string;
  item_ts: string | null;
}

export interface ItemParty {
  id: string;
  name: string;
  entity_type: string;
  link_type: string;
}

export interface TermSheetField {
  value: string;
  source_quote: string | null;
  confidence: number;
  flagged: boolean;
}

export interface ItemList {
  items: ItemOut[];
}

export interface ItemFilters {
  item_type?: ItemType;
  sub_type?: SubType;
  q?: string;
}

export interface ItemReclassify {
  item_type?: ItemType;
  sub_type?: SubType;
  data_layer?: DataLayer;
}

export async function listItems(
  dealId: string,
  filters: ItemFilters = {}
): Promise<ItemOut[]> {
  const params = new URLSearchParams();
  if (filters.item_type) params.set("item_type", filters.item_type);
  if (filters.sub_type) params.set("sub_type", filters.sub_type);
  if (filters.q) params.set("q", filters.q);
  const query = params.toString();
  const path = `/v1/deals/${encodeURIComponent(dealId)}/items${
    query ? `?${query}` : ""
  }`;
  const data = await request<ItemList>(path);
  return data.items;
}

export async function getItem(id: string): Promise<ItemOut> {
  return request<ItemOut>(`/v1/items/${encodeURIComponent(id)}`);
}

export async function reclassifyItem(
  id: string,
  body: ItemReclassify
): Promise<ItemOut> {
  return request<ItemOut>(`/v1/items/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export interface ItemContentChunk {
  id: string;
  chunk_index: number;
  section_path: string | null;
  text: string;
}

export interface ItemContent {
  id: string;
  item_type: ItemType;
  sub_type: SubType | null;
  file_name: string | null;
  content_text: string;
  chunks: ItemContentChunk[];
}

export async function getItemContent(id: string): Promise<ItemContent> {
  return request<ItemContent>(`/v1/items/${encodeURIComponent(id)}/content`);
}

// Multipart upload. Does not use `request` because the browser must set the
// multipart boundary Content-Type itself.
export async function uploadItems(
  dealId: string,
  files: File[]
): Promise<ItemOut[]> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file);
  }
  const res = await fetch(
    `${API_URL}/v1/deals/${encodeURIComponent(dealId)}/items`,
    { method: "POST", body: form, cache: "no-store" }
  );
  if (!res.ok) {
    let problem: ProblemDetail | undefined;
    try {
      problem = (await res.json()) as ProblemDetail;
    } catch {
      problem = undefined;
    }
    throw new ApiError(
      problem?.title ?? `Upload failed with status ${res.status}`,
      res.status,
      problem
    );
  }
  return ((await res.json()) as ItemList).items;
}

// Upload a single file with byte-level progress via XHR (fetch can't report
// upload progress). One request per file enables per-file progress and per-file
// error handling; the endpoint accepts 1..N files either way.
export function uploadItemWithProgress(
  dealId: string,
  file: File,
  onProgress: (fraction: number) => void,
  signal?: AbortSignal
): Promise<ItemOut[]> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append("files", file);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_URL}/v1/deals/${encodeURIComponent(dealId)}/items`);
    const token = getToken();
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        onProgress(event.loaded / event.total);
      }
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          onProgress(1);
          resolve((JSON.parse(xhr.responseText) as ItemList).items);
        } catch {
          reject(new ApiError("Malformed upload response", xhr.status));
        }
        return;
      }
      let problem: ProblemDetail | undefined;
      try {
        problem = JSON.parse(xhr.responseText) as ProblemDetail;
      } catch {
        problem = undefined;
      }
      reject(
        new ApiError(
          problem?.title ?? `Upload failed with status ${xhr.status}`,
          xhr.status,
          problem
        )
      );
    };
    xhr.onerror = () => reject(new ApiError("Network error during upload", 0));
    xhr.onabort = () => reject(new ApiError("Upload cancelled", 0));
    if (signal) {
      signal.addEventListener("abort", () => xhr.abort());
    }
    xhr.send(form);
  });
}

// URL to stream an item's raw bytes (source viewer / download).
export function itemRawUrl(id: string): string {
  return withToken(`${API_URL}/v1/items/${encodeURIComponent(id)}/raw`);
}

// --- Intelligence (Phase 3) ------------------------------------------------

export interface EntitySummary {
  id: string;
  name: string;
  entity_type: string;
  status: string;
}

export interface EntityProfile extends EntitySummary {
  metadata: Record<string, unknown>;
  aliases: string[];
}

export interface ReviewLink {
  link_id: string;
  item_id: string;
  item_title: string | null;
  item_snippet: string;
  link_type: string;
  confidence: number;
  quote_context: string | null;
  entity: EntitySummary;
}

export interface MergeSuggestion {
  id: string;
  score: number;
  status: string;
  evidence: Record<string, unknown>;
  entity_a: EntitySummary;
  entity_b: EntitySummary;
}

export async function getReviewQueue(dealId?: string): Promise<ReviewLink[]> {
  const query = dealId ? `?deal_id=${encodeURIComponent(dealId)}` : "";
  const data = await request<{ links: ReviewLink[] }>(`/v1/review-queue${query}`);
  return data.links;
}

export async function confirmLink(linkId: string): Promise<void> {
  await request(`/v1/links/${encodeURIComponent(linkId)}/confirm`, { method: "POST" });
}

export async function rejectLink(linkId: string): Promise<void> {
  await request(`/v1/links/${encodeURIComponent(linkId)}/reject`, { method: "POST" });
}

export async function getMergeSuggestions(): Promise<MergeSuggestion[]> {
  const data = await request<{ suggestions: MergeSuggestion[] }>("/v1/merge-suggestions");
  return data.suggestions;
}

export async function acceptMerge(id: string): Promise<void> {
  await request(`/v1/merge-suggestions/${encodeURIComponent(id)}/accept`, { method: "POST" });
}

export async function rejectMerge(id: string): Promise<void> {
  await request(`/v1/merge-suggestions/${encodeURIComponent(id)}/reject`, { method: "POST" });
}

export async function getEntity(id: string): Promise<EntityProfile> {
  return request<EntityProfile>(`/v1/entities/${encodeURIComponent(id)}`);
}

export async function getEntityItems(id: string): Promise<ItemOut[]> {
  const data = await request<ItemList>(`/v1/entities/${encodeURIComponent(id)}/items`);
  return data.items;
}

// --- Scope / connectors (Phase 4) ------------------------------------------

export interface Subscription {
  id: string;
  provider: string;
  mailbox: string;
  conversation_ref: string;
  subscribed_via: string;
  created_at: string;
}

export type ScopePolicy = "auto_ingest" | "suggest";

export interface Participant {
  id: string;
  email_address: string;
  policy: ScopePolicy;
  source: string;
  entity_id: string | null;
}

export interface ScopeSuggestion {
  id: string;
  provider: string;
  reason: string;
  preview: { sender?: string; subject?: string; date?: string | null };
  status: string;
  created_at: string;
}

export interface AuditEntry {
  id: string;
  actor: string;
  action: string;
  target_type: string;
  target_id: string | null;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface ScopeScreen {
  subscriptions: Subscription[];
  participants: Participant[];
  suggestions: ScopeSuggestion[];
  audit: AuditEntry[];
}

export async function getScopeScreen(dealId: string): Promise<ScopeScreen> {
  return request<ScopeScreen>(`/v1/deals/${encodeURIComponent(dealId)}/scope`);
}

export async function updateParticipantPolicy(
  id: string,
  policy: ScopePolicy
): Promise<Participant> {
  return request<Participant>(`/v1/participants/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify({ policy }),
  });
}

export async function acceptScopeSuggestion(id: string): Promise<void> {
  await request(`/v1/scope-suggestions/${encodeURIComponent(id)}/accept`, {
    method: "POST",
  });
}

export async function rejectScopeSuggestion(id: string): Promise<void> {
  await request(`/v1/scope-suggestions/${encodeURIComponent(id)}/reject`, {
    method: "POST",
  });
}

// --- Dashboards (Phase 5) --------------------------------------------------

export type PipelineStatus =
  | "approached"
  | "nda_signed"
  | "cim_sent"
  | "ioi_received"
  | "term_sheet_received"
  | "declined";

export interface BuyerPipelineRow {
  buyer_entity_id: string | null;
  buyer_name: string;
  status: PipelineStatus;
  silent: boolean;
  silent_days: number;
  last_contact_at: string | null;
  latest_item_id: string | null;
  latest_snippet: string | null;
  items_count: number;
}

export interface PipelineView {
  rows: BuyerPipelineRow[];
  counts_by_status: Record<string, number>;
}

export interface TermsheetColumn {
  key: string;
  label: string;
}

export interface TermsheetRow {
  item_id: string;
  buyer_name: string | null;
  fields: Record<string, string | null>;
  sources: Record<string, string>;
  flagged_fields: string[];
  item_ts: string | null;
}

export interface TermsheetMatrixView {
  columns: TermsheetColumn[];
  rows: TermsheetRow[];
}

export interface TimelineRow {
  item_id: string;
  item_ts: string | null;
  item_type: string;
  sub_type: string | null;
  title: string | null;
  buyer_entity_id: string | null;
  snippet: string | null;
  is_gap: boolean;
}

export interface TimelineView {
  rows: TimelineRow[];
  next_cursor: string | null;
}

export interface GraphNode {
  data: { id: string; label: string; type: string };
}

export interface GraphEdge {
  data: {
    id: string;
    source: string;
    target: string;
    kind: string;
    weight: number;
  };
}

export interface DealGraph {
  available: boolean;
  nodes: GraphNode[];
  edges: GraphEdge[];
  node_count: number;
  edge_count: number;
  truncated: boolean;
}

export interface OnboardingSummary {
  headline: string;
  buyers_count: number;
  buyers_silent: number;
  termsheets_count: number;
  termsheet_teaser: string | null;
  items_count: number;
  communications_count: number;
  coverage_gaps: { kind: string; subject: string }[];
  generated_at: string;
}

export async function getPipelineView(dealId: string): Promise<PipelineView> {
  return request<PipelineView>(
    `/v1/deals/${encodeURIComponent(dealId)}/views/pipeline`
  );
}

export async function getTermsheetMatrix(
  dealId: string
): Promise<TermsheetMatrixView> {
  return request<TermsheetMatrixView>(
    `/v1/deals/${encodeURIComponent(dealId)}/views/termsheets`
  );
}

export async function getTimelineView(
  dealId: string,
  cursor?: string | null
): Promise<TimelineView> {
  const query = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return request<TimelineView>(
    `/v1/deals/${encodeURIComponent(dealId)}/views/timeline${query}`
  );
}

export async function getDealGraph(dealId: string): Promise<DealGraph> {
  return request<DealGraph>(`/v1/deals/${encodeURIComponent(dealId)}/graph`);
}

export async function getOnboardingSummary(
  dealId: string
): Promise<OnboardingSummary | null> {
  const data = await request<{ summary: OnboardingSummary | null }>(
    `/v1/deals/${encodeURIComponent(dealId)}/onboarding-summary`
  );
  return data.summary;
}

export async function regenerateOnboardingSummary(
  dealId: string
): Promise<OnboardingSummary | null> {
  const data = await request<{ summary: OnboardingSummary | null }>(
    `/v1/deals/${encodeURIComponent(dealId)}/onboarding-summary`,
    { method: "POST" }
  );
  return data.summary;
}

// URL to download the deal export zip (items index, term sheets, timeline).
export function dealExportUrl(dealId: string): string {
  return withToken(`${API_URL}/v1/deals/${encodeURIComponent(dealId)}/export`);
}

// --- Query (SSE) -----------------------------------------------------------

export type QueryIntent = "lookup" | "comparison" | "timeline" | "synthesis";

export interface Citation {
  chunk_id: string;
  item_id: string;
  label: string;
  data_layer: DataLayer;
  snippet: string;
}

export interface QueryBody {
  question: string;
  item_type?: ItemType;
  sub_type?: SubType;
  data_layer?: DataLayer;
}

export interface QueryDone {
  retrieval_ms: number;
  first_token_ms: number;
  latency_ms: number;
  sources: number;
  uncited_claims: number;
  invalid_citations: number;
}

export interface QueryStreamHandlers {
  onIntent?: (intent: QueryIntent) => void;
  onToken: (text: string) => void;
  onCitation: (citation: Citation) => void;
  onDone?: (info: QueryDone) => void;
}

export interface ChunkDetail {
  id: string;
  item_id: string;
  item_title: string | null;
  item_ts: string | null;
  data_layer: DataLayer;
  section_path: string | null;
  text: string;
  file_url: string;
  prev_chunk_id: string | null;
  next_chunk_id: string | null;
}

export async function getChunk(id: string): Promise<ChunkDetail> {
  return request<ChunkDetail>(`/v1/chunks/${encodeURIComponent(id)}`);
}

export async function retryItem(id: string): Promise<ItemOut> {
  return request<ItemOut>(`/v1/items/${encodeURIComponent(id)}/retry`, {
    method: "POST",
  });
}

// POST a question and consume the SSE stream. EventSource is GET-only, so we
// read the fetch ReadableStream and parse SSE frames ourselves.
export async function streamQuery(
  dealId: string,
  body: QueryBody,
  handlers: QueryStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(
    `${API_URL}/v1/deals/${encodeURIComponent(dealId)}/query`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify(body),
      cache: "no-store",
      signal,
    }
  );
  if (res.status === 401) onUnauthorized();
  if (!res.ok || !res.body) {
    let problem: ProblemDetail | undefined;
    try {
      problem = (await res.json()) as ProblemDetail;
    } catch {
      problem = undefined;
    }
    throw new ApiError(
      problem?.title ?? `Query failed with status ${res.status}`,
      res.status,
      problem
    );
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let streamError: ApiError | null = null;

  const handleFrame = (frame: string) => {
    const dataLine = frame
      .split("\n")
      .find((line) => line.startsWith("data:"));
    if (!dataLine) return;
    let event: Record<string, unknown>;
    try {
      event = JSON.parse(dataLine.slice(5).trim());
    } catch {
      return;
    }
    switch (event.type) {
      case "intent":
        handlers.onIntent?.(event.intent as QueryIntent);
        break;
      case "token":
        handlers.onToken(event.text as string);
        break;
      case "citation":
        handlers.onCitation(event as unknown as Citation);
        break;
      case "done":
        handlers.onDone?.(event as unknown as QueryDone);
        break;
      case "error": {
        const problem = event.problem as ProblemDetail | undefined;
        streamError = new ApiError(
          problem?.title ?? "The query failed.",
          problem?.status ?? 500,
          problem
        );
        break;
      }
    }
  };

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let split: number;
    while ((split = buffer.indexOf("\n\n")) >= 0) {
      handleFrame(buffer.slice(0, split));
      buffer = buffer.slice(split + 2);
    }
  }

  // An in-stream error event surfaces as a thrown error for the caller's catch.
  if (streamError) {
    throw streamError;
  }
}
