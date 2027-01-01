import { french, say, t } from "./text";

export type Status = "covered" | "open" | "partial" | "gap" | "unclear" | "out_of_scope";
export type DeadlineStatus = "open" | "closed" | "unknown";
export type Coverage = Partial<Record<Status, number>>;

export interface Tender {
  id: string;
  language: string;
  title: string;
  buyer: string;
  deadline: string | null;
  deadline_status: DeadlineStatus;
  recorded: boolean;
  coverage: Coverage;
  claims: number;
  lacking: { item: string; why: string }[];
  fit: Fit["verdict"];
  blockers: { label: string; text: string }[];
}

export interface Requirement {
  id: string;
  text: string;
  mandatory: boolean;
  points: number | null;
  status: Status;
  section: string;
  evidence: string[];
  missing: string | null;
  name: string;
  passage: string;
  question: string;
}

/** Is it the firm's kind of work? "unknown": not checked for this draft. */
export interface Fit {
  verdict: "core" | "partly" | "outside" | "unknown";
  items: { item: string; main: boolean; who: "ours" | "partner" | "nobody"; record_ids: string[]; why: string }[];
}

export interface Decision {
  verdict: "go" | "no_go_unless_partner";
  blockers: { req_id: string; kind: string; detail: string; label: string }[];
  fit: Fit;
}

export interface Bid {
  id: string;
  tender_id: string;
  title: string;
  buyer: string;
  deadline: string | null;
  deadline_status: DeadlineStatus;
  live: boolean;
  status: "running" | "review" | "approved" | "failed";
  draft: string;
  buyer_draft: string;
  decision: Decision | null;
  requirements: Requirement[];
  issues: string[];
  warnings: { quote: string; why: string; passage: string }[];
  records: Record<string, { name: string; detail: string } | undefined>;
  language: string;
  lacking: { item: string; why: string }[];
  team: string[];
  cost_usd: number | null;
  model_seconds: number | null;
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

async function call<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: { "Accept-Language": french ? "fr" : "en", ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    throw new ApiError(typeof detail === "string" ? say(detail) : t("Request failed ({status})", { status: res.status }), res.status);
  }
  return res.json();
}

export const api = {
  tenders: () => call<{ tenders: Tender[]; live_runs_left: number }>("/tenders"),
  specification: (id: string) => call<{ text: string }>(`/tenders/${id}/specification`),
  createBid: (body: { tender_id: string; live: boolean; draft_anyway?: boolean }) => call<Bid>("/bids", "POST", body),
  bid: (id: string) => call<Bid>(`/bids/${id}`),
  save: (id: string, draft: string) => call<Bid>(`/bids/${id}/draft`, "PUT", { draft }),
  approve: (id: string, draft: string) => call<Bid>(`/bids/${id}/approve`, "POST", { draft }),
  exportUrl: (id: string) => `${import.meta.env.BASE_URL}api/bids/${id}/export.docx`,
};
