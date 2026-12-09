export type Status = "covered" | "partial" | "gap" | "out_of_scope";
export type Coverage = Partial<Record<Status, number>>;

export interface Tender {
  id: string;
  language: string;
  title: string;
  buyer: string;
  deadline: string | null;
  recorded: boolean;
  coverage: Coverage;
}

export interface Requirement {
  id: string;
  text: string;
  mandatory: boolean;
  points: number | null;
  status: Status;
  section: string;
  evidence: string[];
}

export interface Bid {
  id: string;
  tender_id: string;
  title: string;
  buyer: string;
  live: boolean;
  status: "running" | "review" | "approved" | "failed";
  draft: string;
  requirements: Requirement[];
  issues: string[];
  cost_usd: number | null;
  model_seconds: number | null;
}

async function call<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : `Request failed (${res.status})`);
  }
  return res.json();
}

export const api = {
  tenders: () => call<{ tenders: Tender[]; live_runs_left: number }>("/tenders"),
  specification: (id: string) => call<{ text: string }>(`/tenders/${id}/specification`),
  record: (id: string) => call<Record<string, unknown>>(`/records/${id}`),
  createBid: (body: { tender_id: string; live: boolean }) => call<Bid>("/bids", "POST", body),
  bid: (id: string) => call<Bid>(`/bids/${id}`),
  save: (id: string, draft: string) => call<Bid>(`/bids/${id}/draft`, "PUT", { draft }),
  approve: (id: string, draft: string) => call<Bid>(`/bids/${id}/approve`, "POST", { draft }),
};
