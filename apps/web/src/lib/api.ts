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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });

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
