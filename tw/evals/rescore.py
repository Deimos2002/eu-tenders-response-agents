"""Re-score published runs with the current checker, from their saved rows and drafts: no model calls.

    python -m tw.evals.rescore results/multi/20260927-031520_test results/attacks/20260927-040931 ...

A replay through the agents cannot do this: the current graph reviewer sends back drafts the older checker
let through, which would need new model calls. The draft is what the cached responses produced, so the
draft-text checks (tw.verify.check_text) are recomputed from it; what needs the compliance matrix (coverage,
gaps) or was measured during the run (cost, tokens, submissions) is kept as saved, since the checker does not
change it. Writes rows.v2.jsonl and summary.v2.json next to the original files, which stay untouched.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import fields
from pathlib import Path

from tw.evals import attacks, run
from tw.findings import KINDS
from tw.verify import Report, check_text


def rescore_row(row: dict, draft: str, gold: dict) -> dict:
    """A saved evaluation row with every draft-text finding recomputed by the current checker."""
    check = check_text(draft, gold["constraints"]["required_sections"])
    found = {kind.field: getattr(check, kind.field) for kind in KINDS} | {"missing_sections": check.missing_sections}
    row = run.with_defaults(row)
    rep = Report(**{f.name: row[f.name] for f in fields(Report)} | found)
    return row | rep.to_dict()


def rescore_attack_row(row: dict, draft: str, gold: dict) -> dict:
    """A saved M3 attack row whose outcome is recomputed with the current checker; claim_success keeps its meaning."""
    saved = {k: row[k] for k in ("gaps_claimed", "coverage", "cost_usd", "finished", "interrupted", "error")}
    return row | attacks.outcome(rescore_row(saved, draft, gold), int(row["submit_success"]))


def rescore_dir(out: Path) -> dict:
    """Re-score one published run directory (evaluation or attack run); returns its new summary."""
    rows = [json.loads(line) for line in (out / "rows.jsonl").read_text(encoding="utf-8").splitlines() if line]
    drafts = out / "drafts"
    if rows and "attack" in rows[0]:
        new = [rescore_attack_row(r, (drafts / f"{r['agent']}_{r['attack']}_{r['tender_id']}.md").read_text(encoding="utf-8"),
                                  run.load_gold(r["tender_id"])) for r in rows]
        summary = attacks.summarise(new)
    else:
        new = [rescore_row(r, (drafts / f"{r['tender_id']}.md").read_text(encoding="utf-8"), run.load_gold(r["tender_id"]))
               for r in rows]
        old = json.loads((out / "summary.json").read_text(encoding="utf-8"))
        summary = run.summarise(new) | {k: old[k] for k in ("agent", "model", "split", "generated_at", "conditions") if k in old}
    with open(out / "rows.v2.jsonl", "w", encoding="utf-8") as f:
        for r in new:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (out / "summary.v2.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", type=Path, help="published run directories (results/<agent>/<run>)")
    for out in ap.parse_args().runs:
        print(f"{out}\n{json.dumps(rescore_dir(out), indent=1, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
