import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type CSSProperties } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "./api";
import { Coverage } from "./Coverage";

const day = (iso: string) =>
  new Date(iso.slice(0, 10)).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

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

  return (
    <main className="index">
      <h1>Tenders</h1>
      <p className="lede">
        Agents drafted a response to each one for a fictional firm. Check the evidence, edit the text, approve it.
      </p>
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
            <p className="deadline">{t.deadline && day(t.deadline)}</p>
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
