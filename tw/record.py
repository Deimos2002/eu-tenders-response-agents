"""Write data/demo/runs.json, the finished runs the review app opens (no draft where the work is not the firm's), from the response cache (no API calls).

    python -m tw.record          # replay from the cache
    python -m tw.record --live   # run the graph with the configured model (paid calls), caching every response
"""
import asyncio
import json
import os
import sys

from tw.agents.multi import run_multi
from tw.config import load_dotenv
from tw.evals.run import replay_published_conditions, tender_ids
from tw.llm import from_env
from tw.web import RECORDED


def main() -> None:
    load_dotenv()
    if "--live" not in sys.argv:
        os.environ["TW_CACHE_ONLY"] = "1"
    replay_published_conditions()
    llm, runs = from_env(), {}
    for tender_id in tender_ids("all"):
        result = asyncio.run(run_multi(tender_id, llm, draft_anyway=False))
        if result.finished:
            runs[tender_id] = {k: getattr(result, k) for k in (
                "requirements", "matrix", "sections", "draft", "cost_usd", "model_latency_s", "model", "language", "decision", "claims")}
        else:
            print(f"skipped {tender_id}: {result.error}")
    RECORDED.parent.mkdir(exist_ok=True)
    RECORDED.write_text(json.dumps(runs, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
