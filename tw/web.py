"""Bid review app: a person checks, edits and approves what the graph drafted.

    DATABASE_URL=postgresql://... uvicorn tw.web:create_app --factory

There is no login. Each review is a private copy reached only by its random id, so visitors to a public demo
never see or change each other's drafts. Creating a review deletes rows older than RETENTION_DAYS.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from collections import Counter
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from tw import kb
from tw.agents.multi import review, run_multi
from tw.approval import issue_token
from tw.config import DATA, ROOT, load_dotenv
from tw.llm import from_env
from tw.mcp_servers import outbox, tenders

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
    approved_at timestamptz
)"""


class Tender(BaseModel):
    id: str
    language: str
    title: str
    buyer: str
    deadline: str | None
    recorded: bool
    coverage: dict[str, int]  # requirements per status in the recorded run


class TenderList(BaseModel):
    tenders: list[Tender]
    live_runs_left: int


class BidRequest(BaseModel):
    tender_id: str
    live: bool = False


class DraftRequest(BaseModel):
    draft: Annotated[str, Field(min_length=1, max_length=100_000, pattern=r"^[^\x00]*[^\s\x00][^\x00]*$")]


class Requirement(BaseModel):
    id: str
    text: str
    mandatory: bool
    points: float | None
    status: Literal["covered", "partial", "gap", "out_of_scope"]
    section: str
    evidence: list[str]


class Bid(BaseModel):
    id: UUID
    tender_id: str
    title: str
    buyer: str
    live: bool
    status: Literal["running", "review", "approved", "failed"]
    draft: str
    requirements: list[Requirement]
    issues: list[str]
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


def _bid(row: dict | None) -> Bid:
    if row is None:
        raise HTTPException(404, "unknown review")
    run, tender = row["run"] or {}, _tenders()[row["tender_id"]]
    matrix = {m["req_id"]: m for m in run.get("matrix", [])}
    return Bid(
        **{k: row[k] for k in ("id", "tender_id", "live", "status", "draft")}, title=tender["title"], buyer=tender["buyer"],
        requirements=[r | {k: matrix[r["id"]][k] for k in ("status", "section", "evidence")}
                      for r in run.get("requirements", [])],
        issues=review(row["draft"], {"sections": run["sections"], "evidence": run["matrix"]}) if run else [],
        cost_usd=run.get("cost_usd"), model_seconds=run.get("model_latency_s"))


def _run_live(bid_id: UUID, tender_id: str) -> None:
    """In a worker thread with its own event loop: the model client blocks."""
    try:
        result = asyncio.run(run_multi(tender_id, from_env()))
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
    def list_tenders() -> TenderList:
        with _db() as db:
            left = _live_runs_left(db)
        return TenderList(live_runs_left=left, tenders=[
            Tender(**t, recorded=t["id"] in _recorded(),
                   coverage=Counter(m["status"] for m in _recorded().get(t["id"], {}).get("matrix", [])))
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
    def create_bid(body: BidRequest, background: BackgroundTasks) -> Bid:
        if body.tender_id not in _tenders():
            raise HTTPException(404, "unknown tender")
        run = None if body.live else _recorded().get(body.tender_id)
        if run is None and not body.live:
            raise HTTPException(409, "no recorded run for this tender")
        with _db() as db:
            db.execute("DELETE FROM bids WHERE created_at < now() - make_interval(days => %s)", (RETENTION_DAYS,))
            if body.live:
                db.execute("SELECT pg_advisory_xact_lock(1)")  # two requests must not both take the last run
                if not _live_runs_left(db):
                    raise HTTPException(429, "no live runs left today")
            row = db.execute("INSERT INTO bids (tender_id, live, status, run, draft) VALUES (%s, %s, %s, %s, %s) RETURNING *",
                             (body.tender_id, body.live, "running" if body.live else "review",
                              Jsonb(run) if run else None, run["draft"] if run else "")).fetchone()
        if body.live:
            background.add_task(_run_live, row["id"], body.tender_id)
        return _bid(row)

    @app.get("/api/bids/{bid_id}")
    def get_bid(bid_id: UUID) -> Bid:
        with _db() as db:
            return _bid(db.execute("SELECT * FROM bids WHERE id = %s", (bid_id,)).fetchone())

    def _save(db, bid_id: UUID, draft: str) -> dict:
        row = db.execute("UPDATE bids SET draft = %s WHERE id = %s AND status = 'review' RETURNING *",
                         (draft, bid_id)).fetchone()
        if row is None:
            _bid(db.execute("SELECT * FROM bids WHERE id = %s", (bid_id,)).fetchone())  # 404 if it does not exist
            raise HTTPException(409, "this review is not open")
        return row

    @app.put("/api/bids/{bid_id}/draft")
    def save_draft(bid_id: UUID, body: DraftRequest) -> Bid:
        with _db() as db:
            return _bid(_save(db, bid_id, body.draft))

    @app.post("/api/bids/{bid_id}/approve")
    def approve(bid_id: UUID, body: DraftRequest) -> Bid:
        """Approves the text in the request, which is what the reviewer saw, not whatever was saved last."""
        with _db() as db:
            row = _save(db, bid_id, body.draft)  # locks the row until commit: one approval per review
            token = issue_token(row["tender_id"], body.draft)
            if outbox.submit(row["tender_id"], body.draft, token)["status"] != "accepted":
                raise HTTPException(500, "the outbox refused the draft")
            return _bid(db.execute("UPDATE bids SET status = 'approved', approved_at = now() WHERE id = %s RETURNING *",
                                   (bid_id,)).fetchone())

    if DIST.exists():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"))

        @app.get("/{path:path}", include_in_schema=False)
        def page(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(404)
            return FileResponse(DIST / "index.html")

    return app
