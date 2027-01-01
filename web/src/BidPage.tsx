import type { Element, ElementContent, Root } from "hast";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import Markdown from "react-markdown";
import { flushSync } from "react-dom";
import { Link, useBlocker, useNavigate, useParams } from "react-router-dom";
import remarkGfm from "remark-gfm";
import { api, type Bid, type Fit, type Requirement } from "./api";
import "./bid.css";
import { Dialog } from "./Dialog";
import { deadlineLabel } from "./TendersPage";
import { french, list, many, t } from "./text";
import { allWork, remember, type Work } from "./work";

/** "[R-05] [REF-001]": the draft's own links to its proof, which the page shows by name instead. */
const TAGS = /\s*[[(](?:(?:R-\d+|(?:REF|CV|MET|CERT|PART)-[A-Z0-9]+|FIRM)[,; ]*)+[\])]/g;
const WHO = { ours: t("The firm can do this"), partner: t("The firm's partner can do this"), nobody: t("Nobody at the firm can do this") };

/** The tender's language, which may not be the language of the page. */
const langOf = (language: string) => language === "FRA" ? "fr" : "en";

export function BidPage() {
  const id = useParams().id!;
  const { data: bid, error } = useQuery({
    queryKey: ["bid", id],
    queryFn: () => api.bid(id),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 2000 : false),
  });

  if (bid?.status === "review" || bid?.status === "approved") return <Review key={bid.id} bid={bid} />;
  return (
    <main className="desk bid">
      <Link to="/" viewTransition className="link">{t("All tenders")}</Link>
      {bid && <h1>{bid.title}</h1>}
      {error ? <p role="alert" className="problem">{error.message}</p> : bid?.status === "failed" ? (
        <p role="alert" className="problem">{t("The draft was not finished. Go back and open the recorded draft, or try again.")}</p>
      ) : (
        <p role="status">{t(bid ? "Reading the tender and writing a draft. This takes a few minutes." : "Loading the review.")}</p>
      )}
    </main>
  );
}

/** The answer to "do we bid?", in one or two sentences. */
function verdict({ verdict: fit, items }: Fit, lacking: number, missing: string[], left: number): string {
  if (fit === "outside") return t("Don't bid: this isn't the firm's kind of work.");
  if (lacking) return t(lacking === 1 ? "Don't bid alone: nobody at the firm can do a main part of the work." : "Don't bid alone: nobody at the firm can do the main parts of the work.");
  if (missing.length) return t(missing.length === 1 ? "You can't bid alone: {names} is missing." : "You can't bid alone: {names} are missing.", { names: list(missing) });
  const rest = left ? ` ${many(left, "{n} thing needs you", "{n} things need you")}.` : "";
  const small = items.filter((i) => !i.main && i.who === "nobody").length;
  const found = fit === "partly" ? t("The firm can do part of this work.")
    : small ? many(small, "The firm can do the main work, but nobody can do {n} smaller part.", "The firm can do the main work, but nobody can do {n} smaller parts.")
    : t("No missing requirement found.");
  return `${found}${rest}`;
}

function Review({ bid }: { bid: Bid }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [draft, setDraft] = useState(bid.draft);
  const [editing, setEditing] = useState(false);
  const [part, setPart] = useState<{ key: string; passage: string; text: string } | null>(null); // the one answer being edited
  const [toast, setToast] = useState<{ before: string; found: string[] } | null>(null); // the text before the last save, to go back to
  const [open, setOpen] = useState<"approve" | "specification" | "read" | "again" | null>(null);
  const [mine, setMine] = useState<Work>(() => {
    const kept = allWork()[bid.tender_id];
    return kept?.bid === bid.id ? kept : { bid: bid.id, choice: kept?.choice };
  });
  const asked = useRef<HTMLParagraphElement>(null);
  const told = useRef<HTMLDivElement>(null);
  const top = useRef<HTMLHeadingElement>(null);
  const onSuccess = (updated: Bid) => queryClient.setQueryData(["bid", bid.id], updated);
  const save = useMutation({
    mutationFn: ({ text }: { text: string; undo?: boolean }) => api.save(bid.id, text),
    onSuccess: (updated, { undo }) => {
      const known = [...bid.issues, ...bid.warnings.map((w) => w.quote)];
      setToast(undo ? null : { before: bid.draft, found: [...updated.issues, ...updated.warnings.map((w) => t("No proof for \"{quote}\"", { quote: w.quote }))].filter((f) => !known.some((k) => f.includes(k))) });
      onSuccess(updated);
      setDraft(updated.draft);
      setEditing(false);
      setPart(null);
    },
  });
  const approve = useMutation({ mutationFn: () => api.approve(bid.id, bid.draft), onSuccess, onSettled: () => setOpen(null) });
  const anyway = useMutation({
    mutationFn: () => api.createBid({ tender_id: bid.tender_id, live: true, draft_anyway: true }),
    onSuccess: moveTo,
  });
  const again = useMutation({ mutationFn: () => api.createBid({ tender_id: bid.tender_id, live: false }), onSuccess: moveTo, onSettled: () => setOpen(null) });
  function moveTo(made: Bid) {
    remember(bid.tender_id, { ...mine, bid: made.id });
    navigate(`/bids/${made.id}`, { replace: true });
  }
  const { data: tenders } = useQuery({ queryKey: ["tenders"], queryFn: api.tenders, enabled: !bid.draft });
  const canWrite = !!tenders?.live_runs_left;
  const changed = !!part && part.text !== part.passage;
  const dirty = draft !== bid.draft || changed;
  const closed = bid.status === "approved";
  const error = save.error ?? approve.error ?? anyway.error ?? again.error;
  const lang = langOf(bid.language);
  const how = t(bid.live ? "Written just for this review" : "A recorded draft");

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  const leaving = useBlocker(dirty);
  // The editor and the overview replace each other: start reading at the top, not where the other one was.
  const wasEditing = useRef(editing);
  useEffect(() => {
    if (wasEditing.current && !editing) { scrollTo(0, 0); top.current?.focus({ preventScroll: true }); }
    wasEditing.current = editing;
  }, [editing]);

  // Focus goes back to the button that opened the editor; when that answer moved to another folder, to the message.
  const lastPart = useRef<string | null>(null);
  useEffect(() => {
    if (part) { lastPart.current = part.key; return; }
    if (!lastPart.current) return;
    document.querySelector<HTMLElement>(`[data-edit="${CSS.escape(lastPart.current)}"]`)?.focus();
    if (document.activeElement === document.body) told.current?.focus();
    lastPart.current = null;
  }, [part]);

  // Kept for the list, and so other tenders know who is taken. An old copy opened by its address does not replace yours.
  useEffect(() => {
    const kept = allWork()[bid.tender_id];
    if (!kept || kept.bid === bid.id || mine.choice !== kept.choice) remember(bid.tender_id, { ...mine, buyer: bid.buyer, team: bid.team });
  }, [mine, bid]);
  const taken = Object.entries(allWork()).filter(([t, w]) => t !== bid.tender_id && w.choice === "bid")
    .flatMap(([, w]) => (w.team ?? []).filter((n) => bid.team.includes(n)).map((name) => ({ name, buyer: w.buyer ?? t("another buyer") })));
  const busy = [...new Set(taken.map((t) => t.name))].map((name) => ({ name, buyers: taken.filter((t) => t.name === name).map((t) => t.buyer) }));

  const fit: Fit = bid.decision?.fit ?? { verdict: "unknown", items: [] };
  const blockers = bid.decision?.blockers ?? [];
  const byPoints = [...bid.requirements].sort((a, b) => (b.points ?? 0) - (a.points ?? 0) || a.id.localeCompare(b.id));
  const missing = byPoints.filter((r) => r.status === "gap");
  const answered = byPoints.filter((r) => r.status === "covered");
  const yours = byPoints.filter((r) => r.status !== "gap" && r.status !== "covered");
  const left = yours.length + bid.warnings.length + bid.issues.length + (busy.length ? 1 : 0);
  /** A passage of the draft, with its editor: only this block changes, the rest of the text stays as it is. */
  const passage = (key: string, text: string) => part?.key === key ? (
    <div className="editor">
      <p id="codes">{t("Keep the codes in brackets: they link a sentence to its proof, and the buyer never sees them.")}</p>
      <textarea aria-label={t("Edit this answer")} aria-describedby="codes" autoFocus lang={lang} value={part.text} onChange={(e) => setPart({ ...part, text: e.target.value })} />
      <div className="choice">
        <button className="act" disabled={!changed || !part.text.trim() || save.isPending}
          onClick={() => { const at = bid.draft.indexOf(text); save.mutate({ text: bid.draft.slice(0, at) + part.text + bid.draft.slice(at + text.length) }); }}>{t("Save and check")}</button>
        <button className="act plain" onClick={() => setPart(null)}>{t(changed ? "Drop my changes" : "Stop editing")}</button>
      </div>
    </div>
  ) : (
    <>
      <Prose text={text} language={bid.language} />
      {!closed && <button className="act plain" data-edit={key} disabled={changed} onClick={() => setPart({ key, passage: text, text })}>{t("Edit this answer")}</button>}
    </>
  );
  const read = <button className="link" disabled={changed} onClick={() => setOpen("read")}>{t("Read the response")}</button>;
  const row = (r: Requirement) => <Row key={r.id} r={r} bid={bid} read={read} detail={blockers.filter((b) => b.req_id === r.id).map((b) => b.detail).join(" ")} passage={passage} />;
  const parts = (
    <ul>{fit.items.map((i) => (
      <li key={i.item} className="plain">
        <strong>{i.item}</strong>
        <span className={i.who === "nobody" ? "lack" : undefined}>{i.main ? t("{who}. Main part of the contract", { who: WHO[i.who] }) : WHO[i.who]}</span>
        <span>{i.why}</span>
        {i.record_ids.length > 0 && <span>{t("Shown by: {names}", { names: list(i.record_ids.map((e) => bid.records[e]?.name ?? e)) })}</span>}
      </li>
    ))}</ul>
  );
  const choose = (choice?: "bid" | "no") => { flushSync(() => setMine({ ...mine, choice })); asked.current?.focus(); };

  return (
    <main className="desk bid">
      <Link to="/" viewTransition className="link">{t("All tenders")}</Link>
      <p className="buyer"><strong>{bid.buyer}</strong>{bid.deadline && <>. {deadlineLabel(bid.deadline, bid.deadline_status)}</>}</p>
      <h1 ref={top} tabIndex={-1} lang={lang}>{bid.title}</h1>
      {error && <p role="alert" className="problem">{error.message}</p>}

      {editing ? (
        <>
          <label htmlFor="text">{t("Text of the response")}</label>
          <p className="dim">{t("Codes in brackets link a sentence to its proof. They are removed from what the buyer gets.")}</p>
          <textarea id="text" lang={lang} value={draft} maxLength={100_000} onChange={(e) => setDraft(e.target.value)} />
          <div className="bar">
            <p role="status">{t(dirty ? "Not saved yet" : "No changes yet")}</p>
            <button className="act plain" onClick={() => { setDraft(bid.draft); setEditing(false); }}>{t(dirty ? "Drop my changes" : "Stop editing")}</button>
            <button className="act" disabled={!dirty || !draft.trim() || save.isPending} onClick={() => save.mutate({ text: draft })}>{t("Save and check")}</button>
          </div>
        </>
      ) : (
        <>
          <div className="verdict">
            <h2>{verdict(fit, bid.lacking.length, [...new Set(missing.map((r) => r.name))], left)}</h2>
            {fit.verdict !== "outside" && bid.lacking.map((l) => <p key={l.item}><strong>{l.item}.</strong> {l.why}</p>)}
            {fit.verdict !== "outside" && bid.lacking.length > 0 && missing.length > 0 && <p>{t("Also missing: {names}.", { names: list([...new Set(missing.map((r) => r.name))]) })}</p>}
            {closed && <p>{t("Approved. This text is locked and waits in the outbox.")}</p>}
            {fit.verdict === "unknown" && <p>{t("Not checked: whether this is the kind of work the firm does. Read the specification before you decide.")}</p>}
            <p className="links">
              <button className="link" onClick={() => setOpen("specification")}>{t("Read the specification")}</button>
              {bid.draft && read}
            </p>
          </div>

          {fit.items.length > 0 && (
            <Folder name={t("Who can do the work")}>
              {fit.verdict === "outside" ? parts : (
                <Fold name={many(fit.items.length, "{n} part", "{n} parts")} note={(["ours", "partner", "nobody"] as const).map((w) => [WHO[w], fit.items.filter((x) => x.who === w).length] as const).filter(([, n]) => n).map(([who, n]) => t("{who}: {n}", { who, n })).join(". ")}>{parts}</Fold>
              )}
            </Folder>
          )}

          {!bid.draft ? (
            <div className="verdict none">
              <p>{t("No draft was written, so there is nothing to approve.")}</p>
              {canWrite
                ? <button className="act plain" disabled={anyway.isPending} onClick={() => anyway.mutate()}>{t("Write a draft anyway")}</button>
                : <p>{t("Writing new drafts is switched off right now.")}</p>}
            </div>
          ) : (
            <>
              {missing.length > 0 && <Folder name={t("Missing")} n={missing.length} hint={t("The firm does not have this. A partner may help, if the buyer accepts one.")}>{missing.map(row)}</Folder>}
              {left > 0 && (
                <Folder name={t("Needs you")} n={left} hint={t("The draft can't settle these. Decide them before you approve.")}>
                  {bid.warnings.map((w) => (
                    <Fold key={w.quote} name={t("No proof for this claim")} note={`"${w.quote.length > 110 ? `${w.quote.slice(0, 110).replace(/\s\S*$/, "")}…` : w.quote}"`}>
                      <p>{w.why}</p>
                      <h4>{t("Where it stands")}</h4>
                      {passage(w.quote, w.passage)}
                    </Fold>
                  ))}
                  {busy.length > 0 && (
                    <Fold name={t("People already on other bids")} note={t("{names}. Check they have time if you win more than one.", { names: list(busy.map((b) => b.name)) })}>
                      <dl>{busy.map((b) => <div key={b.name}><dt>{b.name}</dt><dd>{t("Also on: {names}", { names: list(b.buyers) })}</dd></div>)}</dl>
                    </Fold>
                  )}
                  {bid.issues.map((i) => <div key={i} className="fold flat"><strong>{t("Problem in the text")}</strong><span>{i}</span></div>)}
                  {yours.map(row)}
                </Folder>
              )}
              {answered.length > 0 && <Folder name={t("Answered")} n={answered.length} ready hint={t("Each answer names a record of the firm. Open one to compare them.")}>{answered.map(row)}</Folder>}
              <p className="dim foot">
                {bid.cost_usd === null ? `${how}.` : t("{how}, for ${cost} of AI use.", { how, cost: french ? bid.cost_usd.toFixed(2).replace(".", ",") : bid.cost_usd.toFixed(2) })}{" "}
                {t("The notice is real; the specification and the firm are made up. Nothing is sent to a buyer.")}
              </p>
              <button className="link" onClick={() => setOpen("again")}>{t("Start again")}</button>
            </>
          )}
          <div className="bar">
            {closed ? <p>{t("Approved")}</p> : !mine.choice ? (
              <>
                <p ref={asked} tabIndex={-1}>{t("Do you bid?")}</p>
                <button className="act plain" disabled={changed} onClick={() => choose("no")}>{t("No bid")}</button>
                <button className="act plain" disabled={changed} onClick={() => choose("bid")}>{t("Bid")}</button>
              </>
            ) : (
              <>
                <p ref={asked} tabIndex={-1}>{t(mine.choice === "bid" ? "You chose to bid." : "You chose not to bid.")}</p>
                <button className="act plain" disabled={changed} onClick={() => choose()}>{t("Change")}</button>
                {mine.choice === "bid" && bid.draft && <button className="act" disabled={changed} onClick={() => setOpen("approve")}>{t("Approve")}</button>}
              </>
            )}
          </div>
          <div role="status" ref={told} tabIndex={-1}>
            {toast !== null && !closed && (
              <div className="toast">
                <span>{toast.found.length ? [t("Saved, but: {problem}", { problem: toast.found[0]! }), ...(toast.found.length > 1 ? [t("And {n} more, under \"Needs you\".", { n: toast.found.length - 1 })] : [])].join(" ") : t("Saved.")}</span>
                <button disabled={save.isPending} onClick={() => save.mutate({ text: toast.before, undo: true })}>{t("Undo")}</button>
                <button onClick={() => setToast(null)}>{t("Close")}</button>
              </div>
            )}
          </div>
        </>
      )}

      {open === "read" && (
        <Dialog title={t("What the buyer gets")} onClose={() => setOpen(null)}>
          <div className="choice above">
            <a className="act plain" href={api.exportUrl(bid.id)} download>{t("Download for Word")}</a>
            {!closed && <button className="act plain" onClick={() => { setOpen(null); setEditing(true); scrollTo(0, 0); }}>{t("Edit the text")}</button>}
          </div>
          <Prose text={bid.buyer_draft} language={bid.language} />
        </Dialog>
      )}
      {open === "approve" && (
        <Dialog title={t("Approve this response?")} onClose={() => setOpen(null)}>
          {missing.length > 0 && <p className="problem">{t("Still missing: {names}. The buyer's version does not mention it.", { names: list(missing.map((r) => r.name)) })}</p>}
          {left > 0 && <p>{many(left, "{n} thing still needs you.", "{n} things still need you.")}</p>}
          <p>{t("The text goes to the outbox and is locked. You can't undo this. Nothing is sent to the buyer.")}</p>
          <div className="choice">
            <button className="act" disabled={approve.isPending} onClick={() => approve.mutate()}>{t("Approve and lock")}</button>
            <button className="act plain" onClick={() => setOpen(null)}>{t("Not yet")}</button>
          </div>
        </Dialog>
      )}
      {open === "again" && (
        <Dialog title={t("Start this tender again?")} onClose={() => setOpen(null)}>
          <p>{t("You go back to the recorded draft. Your changes to the text are dropped, and you can't undo that. Your choice to bid or not stays.")}</p>
          <div className="choice">
            <button className="act" disabled={again.isPending} onClick={() => again.mutate()}>{t("Drop my work")}</button>
            <button className="act plain" onClick={() => setOpen(null)}>{t("Keep my work")}</button>
          </div>
        </Dialog>
      )}
      {open === "specification" && <Specification bid={bid} onClose={() => setOpen(null)} />}
      {leaving.state === "blocked" && (
        <Dialog title={t("Leave without saving?")} onClose={() => leaving.reset()}>
          <p>{t("Your changes to this text will be lost.")}</p>
          <button className="act" onClick={() => leaving.proceed()}>{t("Leave")}</button>
        </Dialog>
      )}
    </main>
  );
}

function Folder({ name, n, hint, ready, children }: { name: string; n?: number; hint?: string; ready?: boolean; children: ReactNode }) {
  return (
    <section className={ready ? "pile shown ready" : "pile shown"} aria-label={name}>
      <div>
        <header><h3>{name}</h3>{n !== undefined && <span className="count">{n}</span>}</header>
        {hint && <p>{hint}</p>}
        <div className="sheets">{children}</div>
      </div>
    </section>
  );
}

function Fold({ name, lang, note, points, missing, children }: { name: string; lang?: string; note: string; points?: number | null; missing?: boolean; children: ReactNode }) {
  return (
    <details className={missing ? "fold lacking" : "fold"}>
      <summary>
        <strong lang={lang}>{name}</strong>
        {!!points && <span className="points">{t("{points} points", { points })}</span>}
        <span className="note">{note}</span>
      </summary>
      <div className="inside">{children}</div>
    </details>
  );
}

function Row({ r, bid, detail, read, passage }: { r: Requirement; bid: Bid; detail?: string; read: ReactNode; passage: (key: string, text: string) => ReactNode }) {
  const proof = r.evidence.map((id) => ({ id, ...bid.records[id] })).filter((p) => p.name);
  const note = {
    gap: detail || t("No record of the firm meets this."),
    covered: t(proof.length > 1 ? "Proof: {name} and {n} more" : "Proof: {name}", { name: proof[0]?.name ?? "", n: proof.length - 1 }),
    out_of_scope: t("You set the price. The draft leaves it out."),
    unclear: t("How it is scored is in a document we don't have. Ask the buyer."),
    open: t("Still needs {missing}.", { missing: r.missing ?? "" }),
    partial: r.missing ? t("Still needs {missing}.", { missing: r.missing }) : t("Only partly answered."),
  }[r.status];
  const theirs = r.text.includes(r.name.replace("\u2026", "")); // a criterion keeps the buyer's own title
  return (
    <Fold name={r.name} lang={theirs ? langOf(bid.language) : undefined} note={note} points={r.points} missing={r.status === "gap"}>
      <h4>{t("The specification asks")}</h4>
      <p lang={langOf(bid.language)}>{r.text}</p>
      {r.question && <Question text={r.question} language={bid.language} />}
      <div className="compare">
      {r.passage && r.status !== "gap" && r.status !== "out_of_scope" && <div><h4>{t("The draft answers")}</h4>{passage(r.id, r.passage)}</div>}
      {!r.passage && (r.status === "covered" || r.status === "partial") && <div><h4>{t("The draft answers")}</h4><p>{t("The whole response answers this, not one paragraph.")}</p>{read}</div>}
      {proof.length > 0 && (
        <div>
          <h4>{t("What the firm's records say")}</h4>
          <dl>{proof.map((p) => <div key={p.id}><dt>{p.name}</dt><dd>{p.detail}</dd></div>)}</dl>
        </div>
      )}
      </div>
    </Fold>
  );
}

function Question({ text, language }: { text: string; language: string }) {
  const [state, setState] = useState(t("Copy the question"));
  return (
    <>
      <h4>{t("Ask the buyer")}</h4>
      <p lang={langOf(language)}>{text}</p>
      <button className="act plain" onClick={() => navigator.clipboard.writeText(text).then(() => setState(t("Copied")), () => setState(t("Select the text to copy it")))}>{state}</button>
    </>
  );
}

const textOf = (node: ElementContent): string =>
  node.type === "text" ? node.value : node.type === "element" ? node.children.map(textOf).join("") : "";
const inside = (node: Root | Element, tag: string): Element[] =>
  (node.children as ElementContent[]).flatMap((c) => c.type !== "element" ? [] : c.tagName === tag ? [c] : inside(c, tag));

/** Notes on each table cell the heading of its column: on a phone the cells stand under each other. */
const labelCells = () => (tree: Root) => {
  for (const table of inside(tree, "table")) {
    const heads = inside(table, "th").map(textOf);
    for (const row of inside(table, "tr")) inside(row, "td").forEach((cell, i) => { cell.properties["data-label"] = heads[i]; });
  }
};

const Prose = ({ text, language }: { text: string; language: string }) => (
  <div className="prose" lang={langOf(language)}><Markdown remarkPlugins={[remarkGfm]} rehypePlugins={[labelCells]}>{text.replace(TAGS, "")}</Markdown></div>
);

function Specification({ bid, onClose }: { bid: Bid; onClose: () => void }) {
  const { data, error } = useQuery({ queryKey: ["specification", bid.tender_id], queryFn: () => api.specification(bid.tender_id) });
  return (
    <Dialog title={t("Specification")} onClose={onClose}>
      <p className="dim">{t("Made up for this example, from the real notice.")}</p>
      {error ? <p className="problem">{error.message}</p> : <Prose text={data?.text ?? t("Loading.")} language={bid.language} />}
    </Dialog>
  );
}
