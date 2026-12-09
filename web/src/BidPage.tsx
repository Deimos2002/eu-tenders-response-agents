import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import Markdown from "react-markdown";
import { useParams } from "react-router-dom";
import remarkGfm from "remark-gfm";
import { api, type Bid } from "./api";

const STATUS = { covered: "Covered", partial: "Partial", gap: "Gap", out_of_scope: "Out of scope" };

export function BidPage() {
  const id = useParams().id!;
  const { data: bid, error } = useQuery({
    queryKey: ["bid", id],
    queryFn: () => api.bid(id),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 2000 : false),
  });

  if (error) return <p role="alert" className="error">{error.message}</p>;
  if (!bid) return <p>Loading review…</p>;
  return (
    <>
      <h1>{bid.title}</h1>
      <p className="dim">
        {bid.buyer} · {bid.live ? "live run" : "recorded run"}
        {bid.model_seconds !== null && ` · ${Math.round(bid.model_seconds)} s of model time`}
        {bid.cost_usd !== null && ` · $${bid.cost_usd.toFixed(3)}`}
      </p>
      {bid.status === "running" && (
        <p role="status" className="notice">The agents are reading the tender and drafting. This takes about a minute.</p>
      )}
      {bid.status === "failed" && (
        <p role="alert" className="error">The run did not finish. Go back and open the recorded draft, or try again.</p>
      )}
      {(bid.status === "review" || bid.status === "approved") && <Review key={bid.id} bid={bid} />}
    </>
  );
}

function Review({ bid }: { bid: Bid }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(bid.draft);
  const [editing, setEditing] = useState(false);
  const [open, setOpen] = useState<"approve" | "specification" | { record: string } | null>(null);
  const onSuccess = (updated: Bid) => queryClient.setQueryData(["bid", bid.id], updated);
  const save = useMutation({ mutationFn: () => api.save(bid.id, draft), onSuccess });
  const approve = useMutation({
    mutationFn: () => api.approve(bid.id, draft),
    onSuccess: (updated) => {
      onSuccess(updated);
      setEditing(false);
    },
    onSettled: () => setOpen(null),
  });
  const dirty = draft !== bid.draft;
  const closed = bid.status === "approved";
  const error = save.error ?? approve.error;
  const count = (s: keyof typeof STATUS) => bid.requirements.filter((r) => r.status === s).length;

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  return (
    <>
      {closed && <p role="status" className="notice">Approved. This exact text is in the outbox and can no longer change.</p>}
      {error && <p role="alert" className="error">{error.message}</p>}
      <div className="columns">
        <section aria-labelledby="requirements">
          <div className="bar">
            <h2 id="requirements">Requirements</h2>
            <button onClick={() => setOpen("specification")}>Read specification</button>
          </div>
          <p className="dim">
            {count("covered")} covered, {count("partial")} partial, {count("gap")} gaps, {count("out_of_scope")} out of scope
          </p>
          <ul className="requirements">
            {bid.requirements.map((r) => (
              <li key={r.id}>
                <p>
                  <strong>{r.id}</strong> <span className={`status ${r.status}`}>{STATUS[r.status]}</span>
                  {r.mandatory && <span className="dim"> Mandatory</span>}
                  {r.points !== null && <span className="dim"> {r.points} points</span>}
                </p>
                <p>{r.text}</p>
                {r.evidence.map((e) => (
                  <button key={e} className="chip" onClick={() => setOpen({ record: e })} aria-label={`Evidence ${e}`}>{e}</button>
                ))}
              </li>
            ))}
          </ul>
        </section>
        <section aria-labelledby="draft">
          <div className="bar">
            <h2 id="draft">Draft response</h2>
            {!closed && (
              <>
                <button onClick={() => setEditing(!editing)}>{editing ? "Preview" : "Edit"}</button>
                <button disabled={!dirty || !draft.trim() || save.isPending} onClick={() => save.mutate()}>Save and check</button>
                <button className="primary" disabled={!draft.trim() || save.isPending} onClick={() => setOpen("approve")}>Approve</button>
              </>
            )}
          </div>
          <div role="status" className={bid.issues.length && !dirty ? "error" : "dim"}>
            {dirty ? "Unsaved changes, not checked yet." : bid.issues.length ? (
              <ul>{bid.issues.map((i) => <li key={i}>{i}</li>)}</ul>
            ) : "The automatic checks found no problems."}
          </div>
          {editing ? (
            <textarea aria-labelledby="draft" value={draft} maxLength={100_000} onChange={(e) => setDraft(e.target.value)} />
          ) : (
            <article><Markdown remarkPlugins={[remarkGfm]}>{draft}</Markdown></article>
          )}
        </section>
      </div>
      {open === "approve" && (
        <Dialog title="Approve this response?" onClose={() => setOpen(null)}>
          <p>The text you see now goes to the outbox and is locked. You cannot undo this.</p>
          {dirty && <p>It has changes that were not checked.</p>}
          {!dirty && bid.issues.length > 0 && <p className="error">The checks still report {bid.issues.length} problem(s).</p>}
          <button className="primary" disabled={approve.isPending} onClick={() => approve.mutate()}>Approve and lock</button>
        </Dialog>
      )}
      {open === "specification" && <Specification id={bid.tender_id} onClose={() => setOpen(null)} />}
      {open !== null && typeof open === "object" && <Evidence id={open.record} onClose={() => setOpen(null)} />}
    </>
  );
}

function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog ref={ref} aria-label={title} onCancel={onClose}>
      <div className="bar">
        <h2>{title}</h2>
        <button onClick={onClose}>Close</button>
      </div>
      {children}
    </dialog>
  );
}

function Specification({ id, onClose }: { id: string; onClose: () => void }) {
  const { data, error } = useQuery({ queryKey: ["specification", id], queryFn: () => api.specification(id) });
  return (
    <Dialog title="Specification" onClose={onClose}>
      {error ? <p className="error">{error.message}</p> : <Markdown remarkPlugins={[remarkGfm]}>{data?.text ?? "Loading…"}</Markdown>}
    </Dialog>
  );
}

function Evidence({ id, onClose }: { id: string; onClose: () => void }) {
  const { data, error } = useQuery({ queryKey: ["record", id], queryFn: () => api.record(id) });
  return (
    <Dialog title={`Evidence ${id}`} onClose={onClose}>
      {error && <p className="error">{error.message}</p>}
      <dl>
        {Object.entries(data ?? {}).map(([key, value]) => (
          <div key={key}>
            <dt>{key.replaceAll("_", " ")}</dt>
            <dd>{show(value)}</dd>
          </div>
        ))}
      </dl>
    </Dialog>
  );
}

function show(value: unknown): string {
  if (Array.isArray(value)) return value.map(show).join(", ");
  if (value && typeof value === "object") return Object.values(value).map(show).join(" · ");
  return String(value ?? "none");
}
