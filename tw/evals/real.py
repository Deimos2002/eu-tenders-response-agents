"""Bid or no bid on real tenders: does the graph decide as the answers written before each run (data/evals/real)?

    python -m tw.evals.real                                                    # score the published runs, no model
    python -m tw.evals.real --run blind-2 --folder ../real-tenders --cap 0.40  # decide again: paid, answers are cached

The buyers' documents are not in the repository: their site does not allow copies. `--folder` holds one directory per
tender, with the extracted text of its documents in `text/*.txt`; docs/08-real-tenders.md links each tender.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from pathlib import Path

from tw.config import ROOT, load_dotenv
from tw.evals.run import RESULTS
from tw.present import lacking

LABELS = ROOT / "data" / "evals" / "real"
RUNS = RESULTS / "real"


def labels(name: str) -> dict[str, dict]:
    found = json.loads((LABELS / f"{name}.json").read_text(encoding="utf-8"))
    return {k: v for k, v in found.items() if not k.startswith("_")}


def score(rows: dict[str, dict], gold: dict[str, dict]) -> dict:
    """Both mistakes apart: a bid on a tender the firm cannot win costs days of work, a refusal costs the contract."""
    asked = {k: r for k, r in rows.items() if "alone" in gold[k]}
    can = [k for k in asked if gold[k]["alone"]]
    return {"tenders": len(rows), "work_right": sum(r["work"] in gold[k]["fit"] for k, r in rows.items()),
            "alone_right": sum(r["alone"] == gold[k]["alone"] for k, r in asked.items()), "alone_of": len(asked),
            "always_no": len(asked) - len(can), "can_bid": len(can),
            "wrong_bids": [k for k, r in asked.items() if r["alone"] and k not in can],
            "wrong_refusals": [k for k in can if not asked[k]["alone"]],
            "cost_usd": round(sum(r["cost_usd"] for r in rows.values()), 3)}


async def decide(llm, spec: str, usage) -> dict:
    """The graph's state at its decision, as in the app, before any drafting."""
    from tw.agents.multi import build_graph
    from tw.hub import all_servers, connect

    servers = {k: v for k, v in all_servers().items() if k in ("firm_kb", "compliance")}
    async with connect(servers) as hub:
        start = {"tender_id": "real", "spec": spec, "revisions": 0, "draft_anyway": False}
        config = {"configurable": {"thread_id": str(time.time_ns())}}
        async for state in build_graph(llm, hub, usage).astream(start, config, stream_mode="values"):
            if state.get("decision"):
                return state
    raise RuntimeError("the graph ended without a decision")


def row(state: dict, label: dict) -> dict:
    decision, text = state["decision"], {r["id"]: r["text"] for r in state["requirements"]}
    fit, missing = decision["fit"], lacking(decision["fit"])
    outside = fit["verdict"] == "outside"
    said = [f"{text[b['req_id']]} {b['detail']}" for b in decision["blockers"]] + [f"{i['item']} {i['why']}" for i in (fit["items"] if outside else missing)]
    return {"work": fit["verdict"], "alone": not (outside or missing or decision["blockers"]),
            "named": any(re.search(p, " ".join(said), re.I) for p in label["decides"]) if label.get("decides") else None,
            "lacking": [i["item"] for i in missing], "blockers": [{"req_id": b["req_id"], "detail": b["detail"]} for b in decision["blockers"]]}


def run(name: str, folder: Path, cap: float) -> dict[str, dict]:
    from tw.agents.multi import Usage
    from tw.llm import from_env, price

    load_dotenv()
    llm, rows, spent = from_env(), {}, 0.0
    for tender, label in labels(name).items():
        if spent > cap:
            print(f"stopped: ${spent:.2f} is over the limit")
            break
        files = sorted((folder / tender / "text").iterdir())
        documents = [next(f for f in files if part in f.name) for part in label["docs"]]
        spec = "\n\n".join(f"# {f.name[:-4]}\n\n{f.read_text(encoding='utf-8')}" for f in documents)
        usage = Usage()
        found = row(asyncio.run(decide(llm, spec, usage)), label)
        cost = price(usage.model or llm.model, usage.input, usage.output) or 0.0
        spent += cost
        rows[tender] = found | {"tokens": usage.input + usage.output, "cost_usd": round(cost, 4)}
        print(tender, found["work"], "can bid alone" if found["alone"] else "cannot bid alone")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", choices=sorted(p.stem for p in LABELS.glob("*.json")), help="decide again on this set")
    parser.add_argument("--folder", type=Path, help="where the tenders' texts are")
    parser.add_argument("--cap", type=float, default=0.40, help="stop after this many dollars at list price")
    args = parser.parse_args()
    if args.run:
        if not args.folder:
            parser.error("--run needs --folder")
        rows = run(args.run, args.folder, args.cap)
        path = RUNS / "latest" / f"{args.run}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(json.dumps(score(rows, labels(args.run)), ensure_ascii=False, indent=1))
        return
    for version in sorted(p for p in RUNS.iterdir() if p.is_dir()):
        rows, gold = {}, {}
        for path in sorted(version.glob("*.json")):
            found, expected = json.loads(path.read_text(encoding="utf-8")), labels(path.stem)
            print(version.name, path.stem, json.dumps(score(found, expected), ensure_ascii=False))
            rows, gold = rows | found, gold | expected
        print(version.name, "all", json.dumps(score(rows, gold), ensure_ascii=False))


if __name__ == "__main__":
    main()
