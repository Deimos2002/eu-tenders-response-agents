import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "./api";

export function TendersPage() {
  const navigate = useNavigate();
  const [search, setSearch] = useState("");
  const { data, error } = useQuery({ queryKey: ["tenders"], queryFn: api.tenders });
  const create = useMutation({ mutationFn: api.createBid, onSuccess: (bid) => navigate(`/bids/${bid.id}`) });

  if (error) return <p role="alert" className="error">{error.message}</p>;
  if (!data) return <p>Loading tenders…</p>;
  const needle = search.toLowerCase();
  const shown = data.tenders.filter((t) => `${t.title} ${t.buyer} ${t.id}`.toLowerCase().includes(needle));

  return (
    <>
      <h1>Tenders</h1>
      <p className="lede">
        Agents have drafted a response to each tender for a fictional consulting firm. Open one to check the evidence
        behind every requirement, edit the text and approve it. Only your link opens your
        copy. Nothing is sent to a buyer.
      </p>
      <p className="dim">The notices are real (TED). The specifications and the firm are synthetic.</p>
      <label className="search">
        Search <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} />
      </label>
      {create.error && <p role="alert" className="error">{create.error.message}</p>}
      <ul className="tenders">
        {shown.map((t) => (
          <li key={t.id}>
            <div>
              <h2>{t.title}</h2>
              <p className="dim">
                {t.buyer} · {t.language === "FRA" ? "French" : "English"} · {t.id}
                {t.deadline && ` · due ${t.deadline.slice(0, 10)}`}
              </p>
            </div>
            <div className="actions">
              {t.recorded && (
                <button className="primary" disabled={create.isPending}
                  onClick={() => create.mutate({ tender_id: t.id, live: false })}>
                  Review draft
                </button>
              )}
              {data.live_runs_left > 0 && (
                <button disabled={create.isPending} onClick={() => create.mutate({ tender_id: t.id, live: true })}>
                  Run agents now
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {shown.length === 0 && <p>No tender matches “{search}”.</p>}
    </>
  );
}
