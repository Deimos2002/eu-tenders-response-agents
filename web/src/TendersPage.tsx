import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, type Bid, type Tender } from "./api";
import { Dialog } from "./Dialog";
import "./tenders.css";
import { capital, day, french, list, many, say, t } from "./text";
import { allWork, remember } from "./work";

/** "Closed 30 Jul 2026" for an archived example, "Due 12 Jan 2027" for an open notice. */
export const deadlineLabel = (deadline: string | null, status: string) =>
  !deadline ? "" : t(status === "closed" ? "Closed {date}" : "Due {date}", { date: day(deadline) });

const PARTNERS = "partners"; // what the firm counts on a partner for, kept in this browser
const MARKS = { bid: t("You chose to bid"), no: t("Not bidding"), open: t("Started"), none: "" };
const LONG = 9; // a folder with more tenders than this starts with the first ones

function storedPartners(): string[] {
  try {
    const found: unknown = JSON.parse(localStorage.getItem(PARTNERS) ?? "[]");
    return Array.isArray(found) ? found.filter((p) => typeof p === "string") : [];
  } catch { return []; }
}

const labels = (t: Tender) => [...new Set(t.blockers.map((b) => b.label))].sort();
/** The server names what is missing in English, which also keys the partners kept in this browser. */
const join = (names: string[]) => list(names.map(say));
const missing = (t: Tender, partners: string[]) => labels(t).filter((l) => !partners.includes(l));
/** The firm can do every main part. Else a partner with a certificate does not help either. */
const suits = (t: Tender) => t.recorded && t.fit !== "outside" && !t.lacking.length;
const canBid = (t: Tender, partners: string[]) => suits(t) && !missing(t, partners).length;
/** Open notices first, the nearest deadline first, unknown deadlines last. */
const byDeadline = (a: Tender, b: Tender) =>
  Number(a.deadline_status === "closed") - Number(b.deadline_status === "closed")
  || (a.deadline ?? "9999").localeCompare(b.deadline ?? "9999");

/** Your own copy of a tender's review if you have one, else a new one. */
async function openTender({ tender_id, live }: { tender_id: string; live: boolean }): Promise<Bid> {
  const mine = allWork()[tender_id];
  if (mine && !live) {
    try {
      const bid = await api.bid(mine.bid);
      if (bid.status !== "failed") return bid;
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 404)) throw e; // deleted after a week without use: start again
    }
  }
  const bid = await api.createBid({ tender_id, live });
  remember(tender_id, { ...mine, bid: bid.id });
  return bid;
}

interface Folder { name: string; needs: string[]; tenders: Tender[] }

function group(tenders: Tender[], needs: (t: Tender) => string[]): Folder[] {
  const folders = new Map<string, Folder>();
  for (const t of tenders) {
    const names = needs(t), name = join(names);
    if (!folders.has(name)) folders.set(name, { name, needs: names, tenders: [] });
    folders.get(name)!.tenders.push(t);
  }
  return [...folders.values()].sort((a, b) => b.tenders.length - a.tenders.length);
}

/** One or two sentences: where you stand, then what holds up the most tenders. */
function headline(all: Tender[], partners: string[], open: boolean): string[] {
  const ready = all.filter((t) => canBid(t, partners));
  const helped = ready.filter((t) => t.blockers.length).length;
  const n = ready.length;
  const first = helped
    ? t(open ? "Nothing blocks a bid on {n} of {all} open tenders, if a partner helps on {helped} of them." : "Nothing blocks a bid on {n} of {all} tenders, if a partner helps on {helped} of them.", { n, all: all.length, helped })
    : n ? t(open ? "Nothing blocks a bid on {n} of {all} open tenders." : "Nothing blocks a bid on {n} of {all} tenders.", { n, all: all.length })
    : t(open ? "Something blocks a bid on each of the {all} open tenders." : "Something blocks a bid on each of the {all} tenders.", { all: all.length });
  const top = group(all.filter((t) => suits(t) && !canBid(t, partners)), (t) => missing(t, partners))[0];
  if (helped || !top) return [first];
  const held = top.tenders.length;
  return [first, n ? many(held, "{n} more depends on {name}.", "{n} more depend on {name}.", { name: top.name }) : many(held, "{n} depends on {name}.", "{n} depend on {name}.", { name: top.name })];
}

export function TendersPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [partners, setPartners] = useState(storedPartners);
  const [work] = useState(allWork);
  const [replacing, setReplacing] = useState<Tender | null>(null);
  const [asking, setAsking] = useState<string[] | null>(null);
  const [toast, setToast] = useState<{ text: string; undo: string[] } | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const { data, error } = useQuery({ queryKey: ["tenders"], queryFn: api.tenders });
  const create = useMutation({
    mutationFn: openTender,
    onSuccess: (bid) => {
      queryClient.setQueryData(["bid", bid.id], bid); // so the next page is complete when the transition starts
      navigate(`/bids/${bid.id}`, { viewTransition: true });
    },
  });

  // The folder that held the pressed button has moved: continue from the sentence that says what changed.
  const settled = useRef(partners);
  useEffect(() => {
    if (settled.current === partners) return;
    settled.current = partners;
    title.current?.focus({ preventScroll: true });
  }, [partners]);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 10_000);
    return () => clearTimeout(timer);
  }, [toast]);

  function count(next: string[]) {
    try { localStorage.setItem(PARTNERS, JSON.stringify(next)); } catch { /* storage is blocked: it lasts for this visit */ }
    setPartners(next);
  }

  if (error) return <main className="desk"><h1>{t("The tenders did not load.")}</h1><p role="alert">{t("{error}. Reload the page to try again.", { error: error.message })}</p></main>;
  if (!data) return <main className="desk"><p role="status">{t("Loading tenders.")}</p></main>;
  const all = [...data.tenders].sort(byDeadline);
  if (!all.length) return (
    <main className="desk">
      <h1>{t("No tenders yet.")}</h1>
      <p>{t("When a tender is added, this page shows what blocks a bid.")}</p>
    </main>
  );

  // Closed tenders are worth sorting only while there is nothing else to show.
  const open = all.filter((t) => t.deadline_status !== "closed");
  const pool = open.length ? open : all;
  const needle = search.trim().toLowerCase();
  const matches = (t: Tender) => `${t.title} ${t.buyer} ${t.id} ${join(labels(t))}`.toLowerCase().includes(needle);
  const shown = pool.filter(matches);
  const past = open.length ? all.filter((t) => t.deadline_status === "closed" && matches(t)) : [];
  const alone = shown.filter((t) => canBid(t, []));
  const helped = group(shown.filter((t) => t.blockers.length && canBid(t, partners)), labels);
  const outside = shown.filter((t) => t.recorded && t.fit === "outside");
  const partial = shown.filter((t) => t.recorded && t.fit !== "outside" && t.lacking.length > 0);
  const held = group(shown.filter((t) => suits(t) && !canBid(t, partners)), (t) => missing(t, partners));
  const unchecked = shown.filter((t) => !t.recorded);
  const undecided = pool.filter((t) => !work[t.id]?.choice);
  const next = undecided.find((t) => canBid(t, [])) ?? undecided.find((t) => canBid(t, partners));
  const opening = create.isPending || create.isSuccess ? create.variables.tender_id : null;
  const list = {
    search: needle, opening, live: data.live_runs_left > 0, dates: open.length > 0,
    onOpen: (t: Tender, live: boolean) => live && work[t.id] ? setReplacing(t) : create.mutate({ tender_id: t.id, live }),
    mark: (t: Tender) => MARKS[work[t.id]?.choice ?? (work[t.id] ? "open" : "none")],
  };

  return (
    <main className="desk">
      <h1 ref={title} tabIndex={-1}>{headline(pool, partners, open.length > 0).flatMap((s, i) => [i ? " " : "", <span key={i}>{s}</span>])}</h1>
      {!open.length && <p className="dim">{t("These are past examples, so you can no longer send a bid.")}</p>}
      <input type="search" aria-label={t("Search")} placeholder={t("Search buyer, subject, missing")}
        value={search} onChange={(e) => setSearch(e.target.value)} />
      {create.error && <p role="alert" className="problem">{t("The tender did not open: {error}", { error: create.error.message })}</p>}
      {shown.length + past.length === 0 && (
        <p>{t("No tender matches \"{search}\".", { search })} <button className="link" onClick={() => setSearch("")}>{t("Clear the search")}</button></p>
      )}

      <div className="board">
        {alone.length + helped.length > 0 && (
          <section aria-labelledby="ready">
            <h2 id="ready">{t("No blocker found: {n}", { n: shown.filter((x) => canBid(x, partners)).length })}</h2>
            {[...alone, ...helped.flatMap((f) => f.tenders)].some((t) => t.fit === "unknown") && <p className="hint">{t("Not checked yet: whether the work suits the firm.")}</p>}
            {alone.length > 0 && <Pile {...list} name={t("Nothing missing")} tenders={alone} ready />}
            {helped.map((f) => (
              <Pile key={f.name} {...list} name={capital(f.name)} tenders={f.tenders} ready>
                <button className="link" onClick={() => setAsking(f.needs)}>{t("You count on a partner. Change")}</button>
              </Pile>
            ))}
          </section>
        )}
        {held.length + partial.length + outside.length + unchecked.length + past.length > 0 && (
          <section aria-labelledby="held">
            <h2 id="held">{held.length ? t("Something missing: {n}", { n: held.reduce((n, f) => n + f.tenders.length, 0) }) : t(partial.length + outside.length ? "Not for this firm" : unchecked.length ? "Not checked yet" : "Too late")}</h2>
            <div className="held">
              {held.map((f) => (
                <Pile key={f.name} {...list} name={capital(f.name)} tenders={f.tenders}>
                  <button className="slot" onClick={() => setAsking(f.needs)}>{t(f.needs.length > 1 ? "What if a partner has them?" : "What if a partner has it?")}</button>
                </Pile>
              ))}
              {partial.length > 0 && <Pile {...list} name={t("Main part isn't ours")} tenders={partial} />}
              {outside.length > 0 && <Pile {...list} name={t("Not the firm's kind of work")} tenders={outside} />}
              {unchecked.length > 0 && <Pile {...list} name={t("No draft yet")} tenders={unchecked} />}
              {past.length > 0 && <Pile {...list} name={t("Deadline passed")} tenders={past} />}
            </div>
          </section>
        )}
      </div>
      <p className="dim foot">
        {t("The notices are real and come from TED, the EU's public notice site. The specifications and the firm are made up. Nothing is sent to a buyer.")}{" "}
        <a className="link" href="https://github.com/Deimos2002/eu-tenders-response-agents">{t("See the code")}</a>
      </p>

      <div className="bar">
        <p>{next ? t("Next to decide: {buyer}", { buyer: next.buyer }) : t(undecided.length < pool.length ? "You decided on every tender nothing blocks." : "Something blocks a bid on every tender.")}</p>
        {next && <button className="act" disabled={create.isPending} onClick={() => list.onOpen(next, false)}>{t("Open the next tender")}</button>}
      </div>
      <div role="status">
        {toast && (
          <div className="toast">
            <span>{toast.text}</span>
            <button onClick={() => { count(toast.undo); setToast(null); }}>{t("Undo")}</button>
          </div>
        )}
      </div>
      {replacing && (
        <Dialog title={t("Write a new draft?")} onClose={() => setReplacing(null)}>
          <p>{t("You already worked on this tender. The new draft takes the place of that work.")}</p>
          <div className="choice">
            <button className="act" onClick={() => { create.mutate({ tender_id: replacing.id, live: true }); setReplacing(null); }}>{t("Write a new draft")}</button>
            <button className="act plain" onClick={() => setReplacing(null)}>{t("Keep my work")}</button>
          </div>
        </Dialog>
      )}
      {asking && (
        <Partner needs={asking} all={pool} partners={partners} onClose={() => setAsking(null)}
          onChange={(changed, text) => { setToast({ text, undo: partners }); count(changed); setAsking(null); }} />
      )}
    </main>
  );
}

function Pile({ name, tenders, ready, search, opening, live, dates, onOpen, mark, children }: {
  name: string; tenders: Tender[]; ready?: boolean; search: string; opening: string | null; live: boolean; dates: boolean;
  onOpen: (t: Tender, live: boolean) => void; mark: (t: Tender) => string; children?: React.ReactNode;
}) {
  const [open, setOpen] = useState(!!ready); // only matters on a phone: wider screens always show the list
  const [everything, setEverything] = useState(false);
  const cut = !everything && !search && tenders.length > LONG ? LONG - 1 : tenders.length;
  const shown = open || !!search;
  return (
    <section className={`pile${ready ? " ready" : ""}${shown ? " shown" : ""}`} aria-label={name}>
      <div>
        <header><h3>{name}</h3><span className="count">{tenders.length}</span></header>
        {children}
        {!search && (
          <button className="link phone" aria-expanded={shown} onClick={() => setOpen(!open)}>
            {shown ? t("Hide the list") : many(tenders.length, "Show {n} tender", "Show {n} tenders")}
          </button>
        )}
        <ul>
          {tenders.slice(0, cut).map((x) => {
            const left = (x.coverage.partial ?? 0) + (x.coverage.open ?? 0) + (x.coverage.unclear ?? 0) + (x.coverage.out_of_scope ?? 0) + x.claims;
            const facts = [mark(x), ready && x.fit === "partly" && t("The firm can do part of it"), dates && (deadlineLabel(x.deadline, x.deadline_status) || t("No deadline published")),
              ready && (left ? many(left, "{n} thing needs you", "{n} things need you") : t("Every answer names a record"))].filter(Boolean).join(". ");
            const text = <><strong>{x.buyer}</strong><span>{x.title}</span>{(facts || x.id === opening) && <span>{x.id === opening ? t("Opening") : facts}</span>}</>;
            return (
              <li key={x.id}>
                {x.recorded ? <button disabled={!!opening} onClick={() => onOpen(x, false)}>{text}</button> : <div>{text}</div>}
                {live && <button className="live" disabled={!!opening} aria-label={t("Write a new draft for {buyer}", { buyer: x.buyer })} onClick={() => onOpen(x, true)}>{t("Write a new draft")}</button>}
              </li>
            );
          })}
        </ul>
        {cut < tenders.length && <button className="link rest" onClick={() => setEverything(true)}>{t("Show {n} more", { n: tenders.length - cut })}</button>}
      </div>
    </section>
  );
}

/** Shows what counting on a partner changes before anything changes. */
function Partner({ needs, all, partners, onClose, onChange }: {
  needs: string[]; all: Tender[]; partners: string[]; onClose: () => void; onChange: (partners: string[], text: string) => void;
}) {
  const name = join(needs), counted = needs.every((n) => partners.includes(n));
  const after = counted ? partners.filter((p) => !needs.includes(p)) : [...new Set([...partners, ...needs])];
  const total = (list: string[]) => all.filter((t) => canBid(t, list)).length;
  const moved = all.filter((t) => canBid(t, partners) !== canBid(t, after));
  const words = [...new Set(moved.flatMap((t) => t.blockers.filter((b) => needs.includes(b.label)).map((b) => b.text)))];
  return (
    <Dialog title={t(counted ? "Stop counting on a partner for: {name}?" : "If a partner has: {name}", { name })} onClose={onClose}>
      <div className="effect">
        <Units label={t("Now")} n={total(partners)} of={all.length} />
        <Units label={t(counted ? "Without the partner" : "With the partner")} n={total(after)} of={all.length} />
        {!counted && (
          <div className="ask">
            <h3>{t("Ask first: the buyer may not accept a partner")}</h3>
            <p>{t("The specification, made up for this example, says:")}</p>
            {words.map((w) => <q key={w}>{w}</q>)}
          </div>
        )}
        <div>
          <h3>{t(counted ? "Blocked again" : "No longer blocked")}</h3>
          <ul>{moved.map((t) => <li key={t.id}>{t.buyer}</li>)}</ul>
        </div>
        {!counted && <p className="dim">{t("The drafts stay the same. They don't mention this or a partner, so you add that yourself.")}</p>}
        <div className="choice">
          <button className="act" onClick={() => onChange(after, t(counted ? "No longer counting on a partner for: {name}." : "Counting on a partner for: {name}.", { name }))}>
            {t(counted ? "Stop counting on a partner" : "Count on a partner")}
          </button>
          <button className="act plain" onClick={onClose}>{t("Leave it as it is")}</button>
        </div>
      </div>
    </Dialog>
  );
}

function Units({ label, n, of }: { label: string; n: number; of: number }) {
  return (
    <div>
      <p>{label}{french ? "\u00a0: " : ": "}{t("nothing blocks")} <strong>{t("{n} of {all}", { n, all: of })}</strong></p>
      <div className="units" aria-hidden="true">{Array.from({ length: of }, (_, i) => <i key={i} className={i < n ? "yes" : undefined} />)}</div>
    </div>
  );
}
