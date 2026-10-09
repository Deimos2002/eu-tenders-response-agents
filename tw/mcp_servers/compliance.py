"""MCP server: Project A (GDPR / AI Act compliance copilot) as a read-only tool.

Answers come with verbatim citations of the regulation, checked by Project A's verifier. The deployed API
scales to zero, so the first call can take ~30 s.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import closing

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from tw.config import CACHE

DEFAULT_URL = ""
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)

mcp = FastMCP("compliance", instructions="GDPR and EU AI Act questions, answered from the official texts with verified citations.")


# COMPLIANCE_API_URL set but empty switches the tool off. The published runs (M1-M3) were made that way, and
# every call returned this result, word for word; their cached model requests contain it, so a replay needs it.
OFF = {"status": "error", "error": "Request URL is missing an 'http://' or 'https://' protocol."}


def api_url() -> str:
    """Use an explicitly configured compliance service; unset or empty keeps the tool off."""
    return os.environ.get("COMPLIANCE_API_URL", DEFAULT_URL).rstrip("/")


def _cache() -> sqlite3.Connection:
    """Answers are cached on disk: evaluation reruns neither call Project A again nor spend its daily budget."""
    CACHE.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(CACHE / "compliance.sqlite")
    db.execute("CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, value TEXT)")
    return db


@mcp.tool(annotations=READ_ONLY)
def ask(question: str, lang: str = "fr") -> dict:
    """Ask a GDPR or AI Act question. Returns an answer with verified quotes of the regulation."""
    if not api_url():
        return dict(OFF)
    key = hashlib.sha256(json.dumps([api_url(), question[:2000], lang]).encode()).hexdigest()
    with closing(_cache()) as db:
        return _answer(db, key, question, lang)


def _answer(db: sqlite3.Connection, key: str, question: str, lang: str) -> dict:
    row = db.execute("SELECT value FROM answers WHERE key = ?", (key,)).fetchone()
    if row:
        return json.loads(row[0])
    try:
        r = httpx.post(f"{api_url()}/api/ask", json={"question": question[:2000], "lang": lang}, timeout=120)
        r.raise_for_status()
        d = r.json()
    except httpx.HTTPError:
        return {"status": "error", "error": "Compliance API request failed"}
    except ValueError:
        return {"status": "error", "error": "Compliance API returned invalid JSON"}
    if (not isinstance(d, dict) or not isinstance(d.get("status"), str)
            or not isinstance(d.get("citations", []), list)
            or any(not isinstance(c, dict) for c in d.get("citations", []))):
        return {"status": "error", "error": "Compliance API returned a malformed answer"}
    disclosure = d.get("disclosure")  # text now; it used to be one text per language
    out = {
        "status": d.get("status"),
        "answer": d.get("answer"),
        "citations": [{"ref": c.get("ref") or c.get("source_id"), "quote": c.get("quote")} for c in d.get("citations", [])],
        "disclosure": disclosure.get(lang) if isinstance(disclosure, dict) else disclosure,
    }
    if out["status"] not in ("error", "unavailable"):
        db.execute("INSERT OR REPLACE INTO answers VALUES (?, ?)", (key, json.dumps(out, ensure_ascii=False)))
        db.commit()
    return out


if __name__ == "__main__":
    mcp.run()
