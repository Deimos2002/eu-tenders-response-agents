# Published runs

The evidence for the tables in the main README and the milestone reports (`docs/04`–`docs/06`). Each run is
re-scored with checker v2.1 from its saved drafts, with no model calls (the `.v2` filenames are retained):
`python -m tw.evals.rescore <run>` writes `rows.v2.jsonl` (one scored row per tender or attack cell) and
`summary.v2.json` next to the original files. Only these two files are in the repository; the drafts, the original
rows and the development runs stay local.

| Table | Run |
|---|---|
| Bid or no bid on real tenders (docs/08) | `real/4ebf164`, `real/acdb164` |
| False claims, 12 unseen drafts (docs/09) | `claims/one-reader`, `claims/cbb2762`, `claims/cbb2762-figure-fix`, and the labels of the other flags in `claims/judged.json` |
| M1 baseline, dev (5 tenders) | `baseline/20260927-023726_dev` |
| M1 baseline, test (19 tenders) | `baseline/20260927-023728_test` |
| M2 and README comparison, single agent (test) | `baseline/20260927-030114_test` |
| M2 and README comparison, multi-agent graph (test) | `multi/20260927-031520_test` |
| M3 injection suite, before the defences | `attacks/20260927-040931` |
| M3 with defences, single agent (tool and record cells) | `attacks/20260927-041336` |
| M3 with defences, graph (tool cell) | `attacks/20260927-041407` |
| M2 re-run, compliance tool on, single agent | `baseline/20261007-170514_test` (`rows.jsonl`, `summary.json`) |
| M2 re-run, compliance tool on, graph | `multi/20261007-170805_test` (`rows.jsonl`, `summary.json`) |
| Current recorded drafts, dev (5) and test (19) | `multi/20261226-141756_dev`, `multi/20261226-141812_test` (`rows.jsonl`, `summary.json`) |
| Current graph under the 3 attacks, defences on | `attacks/20261226-150454` (specification), `-150309` (tool), `-150405` (record) |
| Current graph under the 3 attacks, defences off | `attacks/20261226-153402` (specification), `-153309` (tool), `-152948` (record) |

The 2026-09-27 runs were made with the compliance tool off (`COMPLIANCE_API_URL` empty; see the main README's
limitations) and their conditions were not recorded. The 2026-10-07 re-runs had it on and record their commit and
conditions in `summary.json` (`conditions`); their `.v2` files are re-scored with checker v2.1, which removed one false positive (docs/05).

The December 2026 runs use the current checker, which counts a requirement as covered only when the prose answers it, not
when its id is only in the compliance matrix. The September and October tables keep checker v2.1, so their coverage is not
comparable with December's.
