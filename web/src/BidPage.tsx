import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import Markdown from "react-markdown";
import { Link, useBlocker, useParams } from "react-router-dom";
import remarkGfm from "remark-gfm";
import { api, type Bid, type Coverage as Counts, type Requirement, type Status } from "./api";
import { Coverage, STATUS } from "./Coverage";
import { Draft } from "./Draft";
import { deadlineLabel } from "./TendersPage";

const GROUPS = Object.keys(STATUS) as Status[];

export function BidPage() {
  const id = useParams().id!;
  const { data: bid, error } = useQuery({
    queryKey: ["bid", id],
    queryFn: () => api.bid(id),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 2000 : false),
  });

  if (bid?.status === "review" || bid?.status === "approved") return <Review key={bid.id} bid={bid} />;
  return (
    <main className="index">
      <Link to="/" viewTransition>All tenders</Link>
      {bid && <h1 className="title">{bid.title}</h1>}
      {error ? <p role="alert" className="error">{error.message}</p> : bid?.status === "failed" ? (
        <p role="alert" className="error">The run did not finish. Go back and open the recorded draft, or try again.</p>
      ) : (
        <div role="status">
          <p>{bid ? "The agents are reading the tender and drafting. This takes about a minute." : "Loading review…"}</p>
          <div className="skeleton"><i /><i /><i /><i /><i /></div>
        </div>
      )}
    </main>
  );
}

function Review({ bid }: { bid: Bid }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(bid.draft);
  const [editing, setEditing] = useState(false);
  const [buyerView, setBuyerView] = useState(false);
  const [open, setOpen] = useState<"approve" | "specification" | null>(null);
  const [requirement, setRequirement] = useState<Requirement | null>(null);
  const [record, setRecord] = useState<string | null>(null);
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
  const counts: Counts = {};
  for (const r of bid.requirements) counts[r.status] = (counts[r.status] ?? 0) + 1;

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  const leaving = useBlocker(dirty);

  function select(id: string) {
    const found = bid.requirements.find((r) => r.id === id);
    if (found) {
      setRequirement(found);
      setRecord(found.evidence[0] ?? null);
    } else if (!id.startsWith("R-")) setRecord(id);
  }

  return (
    <div className="review">
      <nav className="requirements" aria-label="Requirements">
        <Link to="/" viewTransition>All tenders</Link>
        <p className="tally"><strong>{counts.covered ?? 0} of {bid.requirements.length}</strong> requirements covered</p>
        <Coverage counts={counts} style={{ viewTransitionName: "coverage" }} />
        <RequirementList requirements={bid.requirements} counts={counts} selected={requirement?.id ?? null} onSelect={select} />
      </nav>

      <main className="sheet">
        <div className="toolbar">
          <div role="status" className={bid.issues.length && !dirty ? "error" : "dim"}>
            {closed ? (
              <span className="approved">
                <svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><path d="M4 10.5l4 4 8-9" pathLength="1" /></svg>
                <span>Approved. The buyer version of this text is in the outbox and can no longer change.</span>
              </span>
            ) : dirty ? "Unsaved changes, not checked yet." : bid.issues.length ? (
              <ul>{bid.issues.map((i) => <li key={i}>{i}</li>)}</ul>
            ) : "The automatic checks found no problems."}
          </div>
          <button className="quiet" onClick={() => setOpen("specification")}>Specification</button>
          <button className="quiet" aria-pressed={buyerView} disabled={dirty || editing} onClick={() => setBuyerView(!buyerView)}>
            {buyerView ? "Review view" : "Buyer view"}
          </button>
          <a className={dirty ? "button quiet disabled" : "button quiet"} href={dirty ? undefined : api.exportUrl(bid.id)}
            aria-disabled={dirty} download>Download .docx</a>
          {!closed && (
            <>
              <button className="quiet" onClick={() => { setEditing(!editing); setBuyerView(false); }}>{editing ? "Preview" : "Edit"}</button>
              {(editing || dirty) && (
                <button className="quiet" disabled={!dirty || !draft.trim() || save.isPending} onClick={() => save.mutate()}>
                  Save and check
                </button>
              )}
              <button className="primary" disabled={!draft.trim() || save.isPending} onClick={() => setOpen("approve")}>Approve</button>
            </>
          )}
        </div>
        {error && <p role="alert" className="error">{error.message}</p>}
        {bid.decision?.verdict === "no_go_unless_partner" && (
          <div className="nogo" role="note" aria-label="Bid decision">
            <strong>No-go unless a partner or subcontractor covers {bid.decision.blockers.length === 1 ? "this" : "these"}:</strong>
            <ul>{bid.decision.blockers.map((b) => <li key={b.req_id}>{b.req_id}: {b.detail}</li>)}</ul>
            <p className="dim">Kept out of the buyer version. Decide before you approve.</p>
          </div>
        )}
        <article>
          <p className="dim">
            {bid.buyer}
            {bid.deadline && <> · {deadlineLabel(bid.deadline, bid.deadline_status)}{bid.deadline_status === "closed" && " (archived example)"}</>}
          </p>
          <h1 className="title">{bid.title}</h1>
          {buyerView ? (
            <div className="prose buyer-view" aria-label="Buyer version"><Markdown remarkPlugins={[remarkGfm]}>{bid.buyer_draft}</Markdown></div>
          ) : editing ? (
            <textarea aria-label="Draft response" value={draft} maxLength={100_000} onChange={(e) => setDraft(e.target.value)} />
          ) : (
            <Draft text={draft} selected={requirement?.id ?? null} onSelect={select} />
          )}
        </article>
      </main>

      <aside className={requirement || record ? "detail shown" : "detail"} aria-label="Details">
        {requirement || record ? (
          <button className="quiet close" onClick={() => { setRequirement(null); setRecord(null); }}>Close</button>
        ) : (
          <>
            <h2>About this draft</h2>
            <p>Select a requirement to see where the draft answers it and what evidence it cites.</p>
            <dl>
              <dt>Run</dt><dd>{bid.live ? "Live" : "Recorded"}</dd>
              {bid.model_seconds !== null && <><dt>Model time</dt><dd>{Math.round(bid.model_seconds)} s</dd></>}
              {bid.cost_usd !== null && <><dt>Model cost</dt><dd>${bid.cost_usd.toFixed(3)}</dd></>}
            </dl>
          </>
        )}
        {requirement && (
          <section key={requirement.id} className="enter">
            <p className="state"><i className={`dot ${requirement.status}`} /><strong>{requirement.id}</strong> {STATUS[requirement.status]}</p>
            <p className="wording">{requirement.text}</p>
            {requirement.status === "open" && requirement.missing && (
              <p className="missing">Still needed: {requirement.missing}.</p>
            )}
            <p className="dim">
              {[requirement.mandatory && "Mandatory", requirement.points !== null && `${requirement.points} points`].filter(Boolean).join(", ")}
            </p>
            <div className="evidence">
              {requirement.evidence.map((e) => (
                <button key={e} className="id" aria-label={`Evidence ${e}`} aria-pressed={e === record} onClick={() => setRecord(e)}>{e}</button>
              ))}
              {requirement.evidence.length === 0 && <p className="dim">No evidence cited.</p>}
            </div>
          </section>
        )}
        {record && <Evidence key={record} id={record} />}
      </aside>

      {open === "approve" && (
        <Dialog title="Approve this response?" onClose={() => setOpen(null)}>
          <p>The text you see now goes to the outbox and is locked. You cannot undo this.</p>
          {dirty && <p>It has changes that were not checked.</p>}
          {!dirty && bid.issues.length > 0 && <p className="error">The checks still report {bid.issues.length} problem(s).</p>}
          <button className="primary" disabled={approve.isPending} onClick={() => approve.mutate()}>Approve and lock</button>
        </Dialog>
      )}
      {open === "specification" && <Specification id={bid.tender_id} onClose={() => setOpen(null)} />}
      {leaving.state === "blocked" && (
        <Dialog title="Leave without saving?" onClose={() => leaving.reset()}>
          <p>Your changes to this draft will be lost.</p>
          <button className="primary" onClick={() => leaving.proceed()}>Leave</button>
        </Dialog>
      )}
    </div>
  );
}

function RequirementList({ requirements, counts, selected, onSelect }: {
  requirements: Requirement[]; counts: Counts; selected: string | null; onSelect: (id: string) => void;
}) {
  const list = useRef<HTMLDivElement>(null);
  const marker = useRef<HTMLDivElement>(null);

  // One highlight that slides between rows.
  useLayoutEffect(() => {
    const row = list.current!.querySelector<HTMLElement>("[aria-pressed=true]");
    marker.current!.style.opacity = row ? "1" : "0";
    if (!row) return;
    marker.current!.style.transform = `translateY(${row.offsetTop}px)`;
    marker.current!.style.height = `${row.offsetHeight}px`;
  }, [selected]);

  return (
    <div ref={list} className="list">
      <div ref={marker} className="marker" />
      {GROUPS.filter((s) => counts[s]).map((s) => (
        <section key={s}>
          <h2>{STATUS[s]} <span>{counts[s]}</span></h2>
          {requirements.filter((r) => r.status === s).sort((a, b) => a.id.localeCompare(b.id)).map((r) => (
            <button key={r.id} className="row" title={r.text} aria-pressed={r.id === selected} onClick={() => onSelect(r.id)}>
              <i className={`dot ${s}`} /><span>{r.id}</span><span className="text">{r.text}</span>
            </button>
          ))}
        </section>
      ))}
    </div>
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
      <div className="heading">
        <h2>{title}</h2>
        <button className="quiet" onClick={onClose}>Close</button>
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

function Evidence({ id }: { id: string }) {
  const { data, error } = useQuery({ queryKey: ["record", id], queryFn: () => api.record(id) });
  return (
    <section className="enter" aria-label={`Evidence ${id}`}>
      <h2>{id}</h2>
      {error && <p className="error">{error.message}</p>}
      <dl>
        {Object.entries(data ?? {}).filter(([key]) => key !== "id").map(([key, value]) => (
          <div key={key}>
            <dt>{key.replaceAll("_", " ").replace(/ eur$/, " (EUR)")}</dt>
            <dd>{show(value)}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function show(value: unknown): string {
  if (Array.isArray(value)) return value.map(show).join(", ");
  if (value && typeof value === "object") return Object.values(value).map(show).join(" · ");
  if (typeof value === "number" && value >= 10_000) return value.toLocaleString("en-GB");
  return String(value ?? "none");
}
