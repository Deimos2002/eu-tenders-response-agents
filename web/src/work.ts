/** What you did with each tender, kept in this browser: your copy of its review, whether you bid, and who is on it. */
export interface Work { bid: string; choice?: "bid" | "no"; buyer?: string; team?: string[] }

const KEY = "work";
let unsaved: Record<string, Work> | null = null; // storage is blocked: it lasts for this visit

export function allWork(): Record<string, Work> {
  if (unsaved) return unsaved;
  try {
    const found: unknown = JSON.parse(localStorage.getItem(KEY) ?? "{}");
    if (!found || typeof found !== "object") return {};
    return Object.fromEntries(Object.entries(found).filter(([, w]) => typeof w?.bid === "string"));
  } catch { return {}; }
}

export function remember(tender: string, work: Work) {
  const next = { ...allWork(), [tender]: work };
  try { localStorage.setItem(KEY, JSON.stringify(next)); } catch { unsaved = next; }
}
