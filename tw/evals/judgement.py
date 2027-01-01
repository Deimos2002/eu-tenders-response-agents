"""Is each sample tender the firm's kind of work, as a careful bid manager would say? Compares the graph's verdicts with answers
written beforehand (data/evals/judgement.json), through the same functions the graph runs.

    python -m tw.evals.judgement            # calls the model; answers are cached
"""
from __future__ import annotations

import argparse
import datetime as dt
import json

from tw.config import ROOT, SPECS, load_dotenv
from tw.evals.run import RESULTS, split_of
from tw.llm import format_cost, from_env, price

GOLD = ROOT / "data" / "evals" / "judgement.json"


def score_fit(verdicts: dict[str, str], gold: dict) -> dict:
    """The costly mistake is a bid on work that is not the firm's: "core" where no careful reader would say so."""
    rows = {i: v in gold[i][0] for i, v in verdicts.items()}
    return {"right": sum(rows.values()), "of": len(rows), "wrong": {i: verdicts[i] for i, ok in rows.items() if not ok},
            "bids_on_work_not_ours": [i for i, v in verdicts.items() if v == "core" and "core" not in gold[i][0]],
            "own_work_turned_down": [i for i, v in verdicts.items() if v == "outside" and "outside" not in gold[i][0]],
            "right_by_split": {s: f"{sum(ok for i, ok in rows.items() if split_of(i) == s)}/{sum(split_of(i) == s for i in rows)}" for s in ("dev", "test")}}


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    from tw.agents.multi import Usage, judge_fit, read_specification

    load_dotenv()
    gold, llm, spent, verdicts = json.loads(GOLD.read_text(encoding="utf-8"))["fit"], from_env(), [], {}
    for i, expected in gold.items():
        usage = Usage()
        verdicts[i] = judge_fit(llm, usage, read_specification(llm, usage, (SPECS / f"{i}.md").read_text(encoding="utf-8")))
        spent.append(price(usage.model or llm.model, usage.input, usage.output))
        print(i, verdicts[i]["verdict"], "expected", " or ".join(expected[0]))
    out = {"model": llm.model, "cost": format_cost(None if None in spent else sum(spent)), "fit": score_fit({i: v["verdict"] for i, v in verdicts.items()}, gold)}
    path = RESULTS / "judgement" / f"{dt.datetime.now():%Y%m%d-%H%M%S}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out | {"fit_items": verdicts}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
