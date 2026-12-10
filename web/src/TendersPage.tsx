import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type CSSProperties } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "./api";
import { Coverage } from "./Coverage";

export const day = (iso: string) =>
  new Date(iso.slice(0, 10)).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

/** "Closed 30 Jul 2026" for an archived example, "Due 12 Jan 2027" for an open notice. */
export const deadlineLabel = (deadline: string | null, status: string) =>
  !deadline ? "" : `${status === "closed" ? "Closed" : "Due"} ${day(deadline)}`;

export function TendersPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const { data, error } = useQuery({ queryKey: ["tenders"], queryFn: api.tenders });
  const create = useMutation({
    mutationFn: api.createBid,
    onSuccess: (bid) => {
      queryClient.setQueryData(["bid", bid.id], bid); // so the next page is complete when the transition starts
      navigate(`/bids/${bid.id}`, { viewTransition: true });
    },
  });

  if (error) return <main className="index"><p role="alert" className="error">{error.message}</p></main>;
  const needle = search.toLowerCase();
  const shown = data?.tenders.filter((t) => `${t.title} ${t.buyer} ${t.id}`.toLowerCase().includes(needle));
  const opening = create.isPending || create.isSuccess ? create.variables.tender_id : null;
  const archived = data?.tenders.filter((t) => t.deadline_status === "closed").length ?? 0;

  return (
    <main className="index">
      <h1>Tenders</h1>
      <p className="lede">
        Agents drafted a response to each one for a fictional firm. Check the evidence, edit the text, approve it.
      </p>
      {archived > 0 && (
        <p className="notice" role="note">
          {archived === data!.tenders.length ? "All" : archived} of these notices are archived examples: their deadlines have
          passed, so they show how the agents work, not tenders you can still answer.
        </p>
      )}
      <input type="search" aria-label="Search" placeholder="Search by title, buyer or notice number"
        value={search} onChange={(e) => setSearch(e.target.value)} />
      {create.error && <p role="alert" className="error">{create.error.message}</p>}
      {!shown && <div className="skeleton" role="status" aria-label="Loading tenders"><i /><i /><i /><i /><i /></div>}
      <ul className="tenders">
        {shown?.map((t, i) => (
          <li key={t.id} style={{ "--i": Math.min(i, 14) } as CSSProperties} className={t.id === opening ? "opening" : undefined}>
            <h2 style={t.id === opening ? { viewTransitionName: "title" } : undefined}>
              {t.recorded ? (
                <button className="open" disabled={create.isPending} onClick={() => create.mutate({ tender_id: t.id, live: false })}>
                  {t.title}
                </button>
              ) : t.title}
            </h2>
            <p className="buyer">{t.buyer}</p>
            {t.recorded ? (
              <Coverage counts={t.coverage} style={t.id === opening ? { viewTransitionName: "coverage" } : undefined} />
            ) : <span className="dim">No draft</span>}
            <p className={`deadline ${t.deadline_status}`}>
              {deadlineLabel(t.deadline, t.deadline_status)}
              {t.deadline_status === "closed" && <span className="tag">Archived</span>}
            </p>
            {data!.live_runs_left > 0 && (
              <button className="quiet live" disabled={create.isPending} onClick={() => create.mutate({ tender_id: t.id, live: true })}>
                Run agents now
              </button>
            )}
          </li>
        ))}
      </ul>
      {shown?.length === 0 && <p>No tender matches “{search}”.</p>}
      <p className="dim foot">
        The notices are real (TED). The specifications and the firm are synthetic. Only your link opens your copy, and
        nothing is sent to a buyer.
      </p>
    </main>
  );
}
