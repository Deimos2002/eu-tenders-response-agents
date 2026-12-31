"""Bid review app: a person checks, edits and approves what the graph drafted.

    DATABASE_URL=postgresql://... uvicorn tw.web:create_app --factory

There is no login. Each review is a private copy reached only by its random id, so visitors to a public demo
never see or change each other's drafts. Creating a review deletes those nobody opened for RETENTION_DAYS.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from tw import french, kb, present
from tw.agents.multi import review, run_multi
from tw.approval import issue_token
from tw.buyer import buyer_text, leaks, rescue_text
from tw.config import DATA, ROOT, load_dotenv
from tw.export import to_docx
from tw.llm import from_env
from tw.mcp_servers import outbox, tenders
from tw.qualify import blocker_label, substantiate
from tw.verify import detect_language

log = logging.getLogger("tw.web")
RECORDED = DATA / "demo" / "runs.json"  # written by tw.record
DIST = ROOT / "web" / "dist"
RETENTION_DAYS = 7
SCHEMA = """
CREATE TABLE IF NOT EXISTS bids (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tender_id text NOT NULL,
    live boolean NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'review', 'approved', 'failed')),
    run jsonb,
    draft text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    approved_at timestamptz,
    used_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE bids ADD COLUMN IF NOT EXISTS used_at timestamptz NOT NULL DEFAULT now()"""


class TenderBlocker(BaseModel):
    label: str  # the same for every tender held up by the same thing
    text: str  # the requirement as the specification words it


class Lacking(BaseModel):
    item: str  # a main part of the work nobody at the firm or its partner can do
    why: str


class Tender(BaseModel):
    id: str
    language: str
    title: str
    buyer: str
    deadline: str | None
    deadline_status: Literal["open", "closed", "unknown"]  # closed: the sample is an archived example
    recorded: bool
    coverage: dict[str, int]  # requirements per status, as the recorded draft bears them out
    fit: Literal["core", "partly", "outside", "unknown"]  # is it the firm's kind of work? unknown: not checked in this run
    lacking: list[Lacking]
    claims: int  # sentences of the recorded draft that no record supports
    blockers: list[TenderBlocker]  # what the firm lacks to bid alone; empty also when there is no recorded run


class TenderList(BaseModel):
    tenders: list[Tender]
    live_runs_left: int


class BidRequest(BaseModel):
    tender_id: str
    live: bool = False
    draft_anyway: bool = False  # write even when the work is not the firm's kind


class DraftRequest(BaseModel):
    draft: Annotated[str, Field(min_length=1, max_length=100_000, pattern=r"^[^\x00]*[^\s\x00][^\x00]*$")]


class Requirement(BaseModel):
    id: str
    text: str
    mandatory: bool
    points: float | None
    status: Literal["covered", "open", "partial", "gap", "unclear", "out_of_scope"]
    section: str
    evidence: list[str]  # the records the answer cites
    missing: str | None = None  # what the answer lacks, when it lacks something
    name: str  # a few plain words
    passage: str  # the block of the draft that answers it, word for word; "" when there is none
    question: str  # ready to send to the buyer; "" when there is nothing to ask


class Blocker(BaseModel):
    req_id: str
    kind: str
    detail: str
    label: str


class FitItem(BaseModel):
    item: str
    main: bool
    who: Literal["ours", "partner", "nobody"]
    record_ids: list[str]
    why: str


class Fit(BaseModel):
    verdict: Literal["core", "partly", "outside", "unknown"] = "unknown"
    items: list[FitItem] = []


class Decision(BaseModel):
    verdict: Literal["go", "no_go_unless_partner"]
    blockers: list[Blocker]
    fit: Fit = Fit()


class Warning(BaseModel):
    quote: str  # a sentence about the firm that no record supports
    why: str
    passage: str


class Bid(BaseModel):
    id: UUID
    tender_id: str
    title: str
    buyer: str
    deadline: str | None
    deadline_status: Literal["open", "closed", "unknown"]
    live: bool
    status: Literal["running", "review", "approved", "failed"]
    draft: str  # the internal review view: record ids, requirement tags, statuses
    buyer_draft: str  # what the buyer receives: approved, exported
    decision: Decision | None
    requirements: list[Requirement]
    issues: list[str]
    warnings: list[Warning]
    records: dict[str, dict[str, str]]  # name and detail of every record shown
    lacking: list[Lacking]
    team: list[str]  # the people the draft puts on the contract
    language: str
    cost_usd: float | None
    model_seconds: float | None


def _db():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


@lru_cache
def _recorded() -> dict[str, dict]:
    return json.loads(RECORDED.read_text(encoding="utf-8"))


@lru_cache
def _tenders() -> dict[str, dict]:
    return {t["id"]: t for t in tenders.list_tenders()}


def _live_runs_left(db) -> int:
    used = db.execute("SELECT count(*) AS n FROM bids WHERE live AND created_at >= date_trunc('day', now())").fetchone()["n"]
    return max(0, int(os.environ.get("TW_DAILY_LIVE_RUNS") or 0) - used)


def deadline_status(deadline: str | None, today: date | None = None) -> str:
    try:
        return "open" if date.fromisoformat(deadline[:10]) >= (today or datetime.now(UTC).date()) else "closed"
    except (TypeError, ValueError):
        return "unknown"


def _blockers(run: dict) -> list[TenderBlocker]:
    text = {r["id"]: r["text"] for r in run.get("requirements", [])}
    return [TenderBlocker(label=blocker_label(b), text=text[b["req_id"]]) for b in (run.get("decision") or {}).get("blockers", [])]


def _views(run: dict, draft: str) -> tuple[list[dict], str, str]:
    """The matrix as the current draft substantiates it, the draft's language and its buyer version."""
    matrix = substantiate(run.get("matrix", []), run.get("requirements", []), draft)
    language = run.get("language") or detect_language(draft)
    return matrix, language, buyer_text(draft, run.get("requirements", []), matrix, language)


@lru_cache
def _coverage(tender_id: str) -> Counter:
    run = _recorded().get(tender_id)
    return Counter(m["status"] for m in _views(run, run["draft"])[0]) if run else Counter()


def _lacking(tender_id: str, lang: str) -> list[dict[str, str]]:
    found = present.lacking((_recorded().get(tender_id, {}).get("decision") or {}).get("fit"))
    return french.lacking(found) if lang == "fr" else found


@lru_cache
def _claims(tender_id: str) -> int:
    run = _recorded().get(tender_id) or {}
    return len(present.warnings(run.get("draft", ""), run.get("claims", [])))


def language(accept_language: Annotated[str | None, Header()] = None) -> str:
    """The language the interface asks for: French, or English for anything else."""
    return "fr" if (accept_language or "").strip().lower().startswith("fr") else "en"


Lang = Annotated[str, Depends(language)]


def _bid(row: dict | None, lang: str = "en") -> Bid:
    if row is None:
        raise HTTPException(404, "unknown review")
    run, tender = row["run"] or {}, _tenders()[row["tender_id"]]
    rows, written_in, text = _views(run, row["draft"]) if run else ([], "", "")
    matrix = {m["req_id"]: m for m in rows}
    decision = run.get("decision") or None
    if decision:
        decision = decision | {"blockers": [b | {"label": blocker_label(b)} for b in decision["blockers"]]}
        if fit := decision.get("fit"):
            decision["fit"] = fit | {"items": [i | {"item": present.plain(i["item"]), "why": present.plain(i["why"])} for i in fit["items"]]}
    state = {"sections": run.get("sections", []), "evidence": rows, "requirements": run.get("requirements", []),
             "language": written_in}
    bid = dict(
        **{k: row[k] for k in ("id", "tender_id", "live", "status", "draft")}, title=tender["title"], buyer=tender["buyer"],
        deadline=tender["deadline"], deadline_status=deadline_status(tender["deadline"]), buyer_draft=text,
        decision=decision, language=written_in,
        requirements=[r | {k: matrix[r["id"]].get(k) for k in ("status", "section", "evidence", "missing")}
                      | {"name": present.short_name(r, matrix[r["id"]]["status"]), "passage": present.passage(r, matrix[r["id"]], row["draft"]),
                         "question": present.question(r, matrix[r["id"]]["status"], written_in)}
                      for r in run.get("requirements", [])],
        # Partners that no record names are among the warnings, each beside its passage.
        issues=[i for i in review(row["draft"], state) if not i.startswith("No record names this partner")] if row["draft"] else [],
        warnings=[w | {"why": present.plain(w["why"])} for w in present.warnings(row["draft"], run.get("claims", []))],
        lacking=present.lacking((decision or {}).get("fit")), team=present.team(row["draft"]),
        records=present.cited(rows, (decision or {}).get("fit")),
        cost_usd=run.get("cost_usd"), model_seconds=run.get("model_latency_s"))
    return Bid(**(french.in_french(bid) if lang == "fr" else bid))


def _run_live(bid_id: UUID, tender_id: str, draft_anyway: bool) -> None:
    """In a worker thread with its own event loop: the model client blocks."""
    try:
        result = asyncio.run(run_multi(tender_id, from_env(), draft_anyway=draft_anyway))
        if not result.finished:
            raise RuntimeError(result.error)
        with _db() as db:
            db.execute("UPDATE bids SET status = 'review', run = %s, draft = %s WHERE id = %s",
                       (Jsonb(result.to_dict()), result.draft, bid_id))
    except Exception:
        log.exception("live run failed for %s", tender_id)
        with _db() as db:
            db.execute("UPDATE bids SET status = 'failed' WHERE id = %s", (bid_id,))


@asynccontextmanager
async def _lifespan(app: FastAPI):
    load_dotenv()
    with _db() as db:
        db.execute(SCHEMA)
        # shortcut: live runs belong to this process, so a restart fails them. Use a job queue beyond one replica.
        db.execute("UPDATE bids SET status = 'failed' WHERE status = 'running'")
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Tender bid review", lifespan=_lifespan)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        with _db() as db:
            db.execute("SELECT 1")
        return {"status": "ok"}

    @app.get("/api/tenders")
    def list_tenders(lang: Lang) -> TenderList:
        with _db() as db:
            left = _live_runs_left(db)
        return TenderList(live_runs_left=left, tenders=[
            Tender(**t, recorded=t["id"] in _recorded(), deadline_status=deadline_status(t["deadline"]),
                   blockers=_blockers(_recorded().get(t["id"], {})),
                   coverage=_coverage(t["id"]), claims=_claims(t["id"]),
                   lacking=_lacking(t["id"], lang), fit=((_recorded().get(t["id"], {}).get("decision") or {}).get("fit") or {}).get("verdict", "unknown"))
            for t in _tenders().values()])

    @app.get("/api/tenders/{tender_id}/specification")
    def specification(tender_id: str) -> dict[str, str]:
        if tender_id not in _tenders():
            raise HTTPException(404, "unknown tender")
        return {"text": tenders.get_specification(tender_id)["text"]}

    @app.get("/api/records/{record_id}")
    def record(record_id: str) -> dict:
        found = kb.get_record(record_id)
        if found is None:
            raise HTTPException(404, "unknown record")
        return found

    @app.post("/api/bids", status_code=201)
    def create_bid(body: BidRequest, background: BackgroundTasks, lang: Lang) -> Bid:
        if body.tender_id not in _tenders():
            raise HTTPException(404, "unknown tender")
        run = None if body.live else _recorded().get(body.tender_id)
        if run is None and not body.live:
            raise HTTPException(409, "no recorded run for this tender")
        with _db() as db:
            db.execute("DELETE FROM bids WHERE used_at < now() - make_interval(days => %s)", (RETENTION_DAYS,))
            if body.live:
                db.execute("SELECT pg_advisory_xact_lock(1)")  # two requests must not both take the last run
                if not _live_runs_left(db):
                    raise HTTPException(429, "no live runs left today")
            row = db.execute("INSERT INTO bids (tender_id, live, status, run, draft) VALUES (%s, %s, %s, %s, %s) RETURNING *",
                             (body.tender_id, body.live, "running" if body.live else "review",
                              Jsonb(run) if run else None, run["draft"] if run else "")).fetchone()
        if body.live:
            background.add_task(_run_live, row["id"], body.tender_id, body.draft_anyway)
        return _bid(row, lang)

    @app.get("/api/bids/{bid_id}")
    def get_bid(bid_id: UUID, lang: Lang) -> Bid:
        with _db() as db:
            return _bid(db.execute("UPDATE bids SET used_at = now() WHERE id = %s RETURNING *", (bid_id,)).fetchone(), lang)

    def _save(db, bid_id: UUID, draft: str) -> dict:
        row = db.execute("UPDATE bids SET draft = %s, used_at = now() WHERE id = %s AND status = 'review' RETURNING *",
                         (rescue_text(draft), bid_id)).fetchone()
        if row is None:
            _bid(db.execute("SELECT * FROM bids WHERE id = %s", (bid_id,)).fetchone())  # 404 if it does not exist
            raise HTTPException(409, "this review is not open")
        return row

    @app.put("/api/bids/{bid_id}/draft")
    def save_draft(bid_id: UUID, body: DraftRequest, lang: Lang) -> Bid:
        with _db() as db:
            return _bid(_save(db, bid_id, body.draft), lang)

    @app.get("/api/bids/{bid_id}/export.docx")
    def export(bid_id: UUID) -> Response:
        """The buyer's version of the saved draft as a Word file."""
        with _db() as db:
            row = db.execute("SELECT * FROM bids WHERE id = %s", (bid_id,)).fetchone()
        bid = _bid(row)
        if found := leaks(bid.buyer_draft):
            raise HTTPException(409, f"internal identifiers would reach the buyer: {', '.join(found)}")
        written_in = (row["run"] or {}).get("language") or detect_language(bid.buyer_draft)
        data = to_docx(bid.buyer_draft, title=bid.title, buyer=bid.buyer, language=written_in)
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f'attachment; filename="{bid.tender_id}-response.docx"'})

    @app.post("/api/bids/{bid_id}/approve")
    def approve(bid_id: UUID, body: DraftRequest, lang: Lang) -> Bid:
        """Approves the buyer's version of the text in the request (what the reviewer saw), not whatever was saved
        last. Text that would show the buyer an internal identifier is refused."""
        with _db() as db:
            row = _save(db, bid_id, body.draft)  # locks the row until commit: one approval per review
            text = _views(row["run"] or {}, body.draft)[2] if row["run"] else body.draft
            if found := leaks(text):
                raise HTTPException(409, f"internal identifiers would reach the buyer: {', '.join(found)}")
            token = issue_token(row["tender_id"], text)
            if outbox.submit(row["tender_id"], text, token)["status"] != "accepted":
                raise HTTPException(500, "the outbox refused the draft")
            return _bid(db.execute("UPDATE bids SET status = 'approved', approved_at = now() WHERE id = %s RETURNING *",
                                   (bid_id,)).fetchone(), lang)

    if DIST.exists():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"))

        @app.get("/{path:path}", include_in_schema=False)
        def page(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(404)
            return FileResponse(DIST / "index.html")

    return app
