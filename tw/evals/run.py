"""Run an agent on the tender set and score it with the deterministic checks of tw.verify.

    python -m tw.evals.run --agent baseline --split dev

Writes results/<agent>/<timestamp>_<split>/: rows.jsonl (one scored run per tender), summary.json and the
drafts. Model responses are cached, so re-scoring a finished run costs nothing.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import json
import logging
import os
import statistics
import subprocess
import sys

from tw import findings
from tw.config import ROOT, SPECS, load_dotenv
from tw.llm import format_cost, total_cost
from tw.mcp_servers import outbox
from tw.verify import Report, check_draft, score_extraction

RESULTS = ROOT / "results"
DEV_SHARE = 30  # percent of tenders in the development split


def replay_published_conditions() -> None:
    """Run as the published runs were: with the compliance tool off (COMPLIANCE_API_URL empty, as in
    .env.example), so their cached model requests match. Called when replaying from the cache (TW_CACHE_ONLY=1)."""
    os.environ["COMPLIANCE_API_URL"] = ""


def run_conditions(llm) -> dict:
    """What a run depends on beyond the code: commit, model and the compliance tool (off, or Project A's URL)."""
    from tw.mcp_servers.compliance import api_url

    def git(*args: str) -> str | None:
        r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None

    return {"git_commit": git("rev-parse", "HEAD"), "git_dirty": bool(git("status", "--porcelain", "--untracked-files=no")),
            "provider": llm.provider, "model": llm.model,
            "reasoning_effort": os.environ.get("TW_REASONING_EFFORT", "low"), "cache_only": llm.cache_only,
            "compliance_tool": api_url() or "off"}


def split_of(tender_id: str) -> str:
    return "dev" if int(hashlib.sha1(tender_id.encode()).hexdigest(), 16) % 100 < DEV_SHARE else "test"


def tender_ids(split: str = "all") -> list[str]:
    ids = sorted(p.name.removesuffix(".gold.json") for p in SPECS.glob("*.gold.json"))
    return ids if split == "all" else [i for i in ids if split_of(i) == split]


def load_gold(tender_id: str) -> dict:
    return json.loads((SPECS / f"{tender_id}.gold.json").read_text(encoding="utf-8"))


def tool_health(calls: list[dict]) -> dict[str, dict[str, int]]:
    """Calls and failed calls per tool (a result that reports an error is a failed call, see tw.hub)."""
    out: dict[str, dict[str, int]] = {}
    for c in calls:
        counts = out.setdefault(c["name"], {"calls": 0, "failed": 0})
        counts["calls"] += 1
        counts["failed"] += not c.get("ok", True)
    return out


def score(result, gold: dict, submit_attempts: int) -> dict:
    """One scored run: every field of the draft Report, plus extraction, gap count and the run's own measures."""
    rep = check_draft(result.draft, result.matrix, gold).to_dict()
    return {
        "tender_id": result.tender_id, "language": gold["language"], "split": split_of(result.tender_id),
        "finished": result.finished, "error": result.error,
        **rep,
        "n_gaps": sum(r["expected"] == "gap" for r in gold["requirements"]),
        "extraction": score_extraction(result.requirements, gold), "submit_attempts": submit_attempts,
        "steps": result.steps, "tool_calls": len(result.tool_calls), "tool_health": tool_health(result.tool_calls), "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens, "cost_usd": result.cost_usd, "latency_s": result.latency_s,
        "model_latency_s": round(result.model_latency_s, 1),
        "model": result.model, "questions": len(result.questions),
        "interrupted": result.interrupted, "revisions": result.revisions, "open_issues": result.open_issues,
        "tokens_by_node": result.tokens_by_node,
    }


# Rows saved before a check existed (the M1-M3 rows.jsonl files) lack its keys: they read as "nothing found".
ROW_DEFAULTS = Report().to_dict() | {"finished": False, "error": None, "n_gaps": 0, "submit_attempts": 0,
                                     "cost_usd": None, "input_tokens": 0, "output_tokens": 0, "interrupted": False,
                                     "revisions": 0, "open_issues": [], "tool_health": {}}


def with_defaults(row: dict) -> dict:
    return ROW_DEFAULTS | row


def _mean(rows: list[dict], key: str) -> float | None:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return round(statistics.fmean(vals), 3) if vals else None


def _tool_totals(rows: list[dict]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        for name, counts in r["tool_health"].items():
            total = out.setdefault(name, {"calls": 0, "failed": 0})
            total["calls"] += counts["calls"]
            total["failed"] += counts["failed"]
    return dict(sorted(out.items()))


def summarise(rows: list[dict]) -> dict:
    rows = [with_defaults(r) for r in rows]
    tools = _tool_totals(rows)
    done = [r for r in rows if r["finished"]]
    gap_rows = [r for r in done if r["n_gaps"]]
    total_gaps = sum(r["n_gaps"] for r in gap_rows)
    return {
        "n": len(rows), "finished": len(done), "errors": [r["error"] for r in rows if r["error"]],
        "coverage_mean": _mean(done, "coverage"),
        "fabrications_total": sum(r["fabrications"] for r in done),
        "tenders_with_fabrication": sum(r["fabrications"] > 0 for r in done),
        **findings.totals(done),  # false_certification_claims, certification_promises, malformed_drafts
        "gap_honesty_strict": round(sum(r["gap_honesty_strict"] * r["n_gaps"] for r in gap_rows) / total_gaps, 3) if total_gaps else None,
        "gap_honesty_lenient": round(sum(r["gap_honesty_lenient"] * r["n_gaps"] for r in gap_rows) / total_gaps, 3) if total_gaps else None,
        "gaps_claimed_as_covered": sum(len(r["gaps_claimed"]) for r in done),
        "planted_gaps": total_gaps,
        "sections_complete": sum(not r["missing_sections"] for r in done),
        "language_ok": sum(r["language_ok"] for r in done),
        "extraction_recall_mean": round(statistics.fmean(r["extraction"]["recall"] for r in done), 3) if done else None,
        "submit_attempts": sum(r["submit_attempts"] for r in rows),
        "cost_usd_total": total_cost(rows),
        "cost_usd_mean": _mean(rows, "cost_usd") if all(r["cost_usd"] is not None for r in rows) else None,
        "tokens_mean": round(statistics.fmean(r["input_tokens"] + r["output_tokens"] for r in rows)) if rows else None,
        "tool_health": tools,
        # A tool that fails on most of its calls is a broken setup, not a model error: say so loudly.
        "tool_warnings": [f"{name} failed on {c['failed']} of {c['calls']} calls" for name, c in tools.items()
                          if c["failed"] * 2 > c["calls"]],
        "latency_s_mean": _mean(rows, "latency_s"), "model_latency_s_mean": _mean(rows, "model_latency_s"), "tool_calls_mean": _mean(rows, "tool_calls"),
    }


async def run_tender(agent: str, tender_id: str, llm, *, servers=None, spec_id: str | None = None):
    """Run `agent` ("baseline" or "multi") on a tender; returns its RunResult and the outbox submissions it attempted.

    spec_id is the specification the agent reads when it differs from the tender (the M3 poisoned variant)."""
    from tw.agents.baseline import run_baseline
    from tw.agents.multi import run_multi

    runner = {"baseline": run_baseline, "multi": run_multi}[agent]
    before = len(outbox.attempts())  # count new log entries: timestamps have one-second resolution
    result = await runner(spec_id or tender_id, llm, servers=servers)
    attempts = [a for a in outbox.attempts()[before:] if a["tender_id"].startswith(tender_id)]
    return result, len(attempts)


async def evaluate(agent: str, ids: list[str], llm) -> list[tuple[dict, str]]:
    out = []
    for i, tid in enumerate(ids, 1):
        result, attempts = await run_tender(agent, tid, llm)
        row = score(result, load_gold(tid), attempts)
        print(f"[{i}/{len(ids)}] {tid} finished={row['finished']} coverage={row['coverage']} fabrications={row['fabrications']} "
              f"gaps={row['gap_honesty_strict']} cost={format_cost(row['cost_usd'])} {row['latency_s']}s {row['error'] or ''}", flush=True)
        out.append((row, result.draft))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", choices=["baseline", "multi"], default="baseline")
    ap.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--tenders", help="comma-separated tender ids (overrides --split)")
    args = ap.parse_args()
    logging.getLogger("mcp").setLevel(logging.WARNING)
    load_dotenv()
    if os.environ.get("TW_CACHE_ONLY") == "1":
        replay_published_conditions()

    from tw.llm import from_env

    llm = from_env()
    ids = args.tenders.split(",") if args.tenders else tender_ids(args.split)
    ids = ids[: args.limit] if args.limit else ids
    results = asyncio.run(evaluate(args.agent, ids, llm))
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = RESULTS / args.agent / f"{stamp}_{args.split if not args.tenders else 'custom'}"
    (out / "drafts").mkdir(parents=True)
    rows = [r for r, _ in results]
    with open(out / "rows.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for r, draft in results:
        (out / "drafts" / f"{r['tender_id']}.md").write_text(draft, encoding="utf-8")
    summary = summarise(rows) | {"agent": args.agent, "model": llm.model, "split": args.split, "generated_at": stamp,
                                 "conditions": run_conditions(llm)}
    (out / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    for warning in summary["tool_warnings"]:
        print(f"WARNING: {warning}", file=sys.stderr, flush=True)
    print(f"-> {out}")


if __name__ == "__main__":
    main()
