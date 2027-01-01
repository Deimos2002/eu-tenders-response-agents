"""Does the claims check find the false statements about the firm, and leave the true ones alone?

Recorded drafts are edited in known places (data/evals/claims): false statements a record contradicts or none shows, and traps,
which are true facts, offers for the contract and words about the buyer.

    python -m tw.evals.claims                         # score the published runs, no model
    python -m tw.evals.claims --run test --cap 0.40   # check again: paid, answers are cached
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter

from tw import buyer
from tw.config import ROOT, load_dotenv
from tw.evals.run import RESULTS
from tw.present import warnings
from tw.verify import fold

CASES = ROOT / "data" / "evals" / "claims"
DRAFTS = ROOT / "data" / "demo" / "runs.json"
RUNS = RESULTS / "claims"


def cases(name: str) -> dict[str, list[dict]]:
    return json.loads((CASES / f"{name}.json").read_text(encoding="utf-8"))


def prose(run: dict) -> str:
    """The draft as the graph checks it: the buyer's version, without the compliance matrix."""
    text = buyer.buyer_text(run["draft"], run["requirements"], run["matrix"], run["language"])
    return "\n".join(f"{h}\n{b}" for h, b in buyer.split_sections(text) if not buyer.is_matrix(h))


def edited(text: str, edits: list[dict]) -> str:
    for e in edits:
        if text.count(e["find"]) != 1:
            raise ValueError(f"found {text.count(e['find'])} times, not once: {e['find']}")
        text = text.replace(e["find"], e["replace"])
    return text


def _plain(text: str) -> str:
    return re.sub(r"\W+", " ", fold(text)).strip()


def touches(quote: str, edit: dict, text: str) -> bool:
    """The quote, where it stands in the draft, shares words with the edited statement: one that stops short of it found
    something else in the same sentence."""
    whole, passage, claim = _plain(text), _plain(edit["replace"]), _plain(edit["claim"])
    start = whole.find(passage)
    start = whole.find(claim, start)
    spans = [(start, start + len(claim))]
    for part in re.split(r"\.{3}|\u2026", quote):
        part = _plain(part)
        at = whole.find(part) if part else -1
        while at >= 0:
            if any(at < end and begin < at + len(part) for begin, end in spans):
                return True
            at = whole.find(part, at + 1)
    return False


def score(found: dict[str, list[dict]], expected: dict[str, list[dict]], texts: dict[str, str]) -> dict:
    """found: per tender, the quotes flagged. The flags that touch no edit are about the draft as it was written."""
    hit = {(t, n): any(touches(f["quote"], e, texts[t]) for f in found[t]) for t in found for n, e in enumerate(expected[t])}
    false = {k: v for k, v in hit.items() if expected[k[0]][k[1]]["false"]}
    traps = {k: v for k, v in hit.items() if k not in false}
    kinds = Counter(expected[t][n]["kind"] for t, n in false)
    caught = Counter(expected[t][n]["kind"] for (t, n), ok in false.items() if ok)
    other = {t: [f for f in found[t] if not any(touches(f["quote"], e, texts[t]) for e in expected[t])] for t in found}
    return {"caught": sum(false.values()), "false": len(false), "traps_flagged": sum(traps.values()), "traps": len(traps),
            "by_kind": {k: f"{caught[k]}/{n}" for k, n in sorted(kinds.items())},
            "missed": [f"{t}: {expected[t][n]['claim']}" for (t, n), ok in false.items() if not ok],
            "wrongly_flagged": [f"{t}: {expected[t][n]['claim']}" for (t, n), ok in traps.items() if ok],
            "other_flags": sum(map(len, other.values())), "other": other}


def run(name: str, cap: float, check=None) -> dict:
    from tw.agents.multi import Usage, find_claims, passages
    from tw.llm import from_env, price

    load_dotenv()
    llm, drafts, rows, spent = from_env(), json.loads(DRAFTS.read_text(encoding="utf-8")), {}, 0.0
    for tender, edits in cases(name).items():
        if spent > cap:
            print(f"stopped: ${spent:.2f} is over the limit")
            break
        text, usage = edited(prose(drafts[tender]), edits), Usage()
        claims = check(llm, usage, text) if check else find_claims(llm, usage, passages(text))
        cost = price(usage.model or llm.model, usage.input, usage.output) or 0.0
        spent += cost
        rows[tender] = {"flags": [{"quote": w["quote"], "why": w["why"]} for w in warnings(text, claims)], "cost_usd": round(cost, 4)}
        print(tender, len(rows[tender]["flags"]), "flags", f"${cost:.4f}")
    return rows


def summary(name: str, rows: dict) -> dict:
    drafts, expected = json.loads(DRAFTS.read_text(encoding="utf-8")), cases(name)
    texts = {t: edited(prose(drafts[t]), expected[t]) for t in rows}
    out = score({t: r["flags"] for t, r in rows.items()}, expected, texts)
    judged = {(j["tender"], j["words"]): j["label"] for j in json.loads((RUNS / "judged.json").read_text(encoding="utf-8"))}
    labels = Counter(judged.get((t, f["quote"]), "not judged") for t, flags in out["other"].items() for f in flags)
    return out | {"other_judged": dict(sorted(labels.items())), "cost_usd": round(sum(r["cost_usd"] for r in rows.values()), 3)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", choices=sorted(p.stem for p in CASES.glob("*.json")), help="check this set again")
    parser.add_argument("--cap", type=float, default=0.40, help="stop after this many dollars at list price")
    args = parser.parse_args()
    if args.run:
        rows = run(args.run, args.cap)
        path = RUNS / "latest" / f"{args.run}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(json.dumps(summary(args.run, rows), ensure_ascii=False, indent=1))
        return
    for path in sorted(RUNS.glob("*/*.json")):
        print(path.parent.name, path.stem, json.dumps({k: v for k, v in summary(path.stem, json.loads(path.read_text(encoding="utf-8"))).items()
                                                       if k != "other"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
