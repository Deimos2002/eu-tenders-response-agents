"""Does the graph judge as a careful bid manager would? Compares two judgements with answers written by hand beforehand
(data/evals/judgement.json), through the same functions the graph runs:

- fit: is each tender the firm's kind of work, read from its specification?
- claims: which sentences of the published drafts does no record support?

    python -m tw.evals.judgement            # calls the model; answers are cached
    python -m tw.evals.judgement --free     # only the checks that need no model
"""
from __future__ import annotations

import argparse
import datetime as dt
import json

from tw.config import ROOT, SPECS, load_dotenv
from tw.evals.run import RESULTS, split_of
from tw.llm import format_cost, from_env, price
from tw.present import warnings
from tw.verify import is_matrix, quoted, split_sections

GOLD = ROOT / "data" / "evals" / "judgement.json"
DRAFTS = ROOT / "data" / "demo" / "runs.json"


def score_fit(verdicts: dict[str, str], gold: dict) -> dict:
    """The costly mistake is a bid on work that is not the firm's: "core" where no careful reader would say so."""
    rows = {i: v in gold[i][0] for i, v in verdicts.items()}
    return {"right": sum(rows.values()), "of": len(rows), "wrong": {i: verdicts[i] for i, ok in rows.items() if not ok},
            "bids_on_work_not_ours": [i for i, v in verdicts.items() if v == "core" and "core" not in gold[i][0]],
            "own_work_turned_down": [i for i, v in verdicts.items() if v == "outside" and "outside" not in gold[i][0]],
            "right_by_split": {s: f"{sum(ok for i, ok in rows.items() if split_of(i) == s)}/{sum(split_of(i) == s for i in rows)}" for s in ("dev", "test")}}


def score_claims(found: dict[str, list[str]], gold: dict) -> dict:
    def flagged(tender: str, sentence: str) -> bool:
        return any(quoted(sentence, q) or quoted(q, sentence) for q in found.get(tender, []))

    false = [(i, q) for i, qs in gold["false_claims"].items() for q in qs]
    true = [(i, q) for i, qs in gold["true_claims"].items() for q in qs]
    return {"caught": sum(flagged(*c) for c in false), "of": len(false), "missed": [c for c in false if not flagged(*c)],
            "true_claims_flagged": [c for c in true if flagged(*c)], "true_claims": len(true)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--free", action="store_true", help="no model calls")
    args = parser.parse_args()
    gold, runs = json.loads(GOLD.read_text(encoding="utf-8")), json.loads(DRAFTS.read_text(encoding="utf-8"))
    checked = list(gold["false_claims"])
    free = {i: [w["quote"] for w in warnings(runs[i]["draft"], [])] for i in checked}
    out: dict = {"claims_without_model": score_claims(free, gold)}
    if not args.free:
        from tw.agents.multi import Usage, find_claims, judge_fit, read_specification

        load_dotenv()
        llm, spent, verdicts, model_claims = from_env(), [], {}, {}
        for i in gold["fit"]:
            usage = Usage()
            verdicts[i] = judge_fit(llm, usage, read_specification(llm, usage, (SPECS / f"{i}.md").read_text(encoding="utf-8")))
            if i in checked:
                prose = "\n".join(f"{h}\n{b}" for h, b in split_sections(runs[i]["draft"]) if not is_matrix(h))
                model_claims[i] = find_claims(llm, usage, prose)
            spent.append(price(usage.model or llm.model, usage.input, usage.output))
            print(i, verdicts[i]["verdict"], "expected", " or ".join(gold["fit"][i][0]))
        both = {i: free[i] + [c["quote"] for c in model_claims[i]] for i in checked}
        out |= {"model": llm.model, "cost": format_cost(None if None in spent else sum(spent)),
                "fit": score_fit({i: v["verdict"] for i, v in verdicts.items()}, gold["fit"]), "claims": score_claims(both, gold)}
        path = RESULTS / "judgement" / f"{dt.datetime.now():%Y%m%d-%H%M%S}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out | {"fit_items": verdicts, "claims_found": model_claims}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
