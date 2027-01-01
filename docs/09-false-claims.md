# 09: Finding claims the firm cannot prove

1 January 2027, `gpt-5-mini` on Azure OpenAI. Code: `find_claims` in `tw/agents/multi.py`, `tw/evals/claims.py`. Cases:
`data/evals/claims/`. Published runs: `results/claims/`.

After a draft is written, the graph looks for statements about the firm that its records do not prove, sends them back to the writer
and shows what is left to the person who approves. A missed one is a false statement in a signed bid. A wrong flag costs a minute
of reading, and after enough of them nobody reads the flags.

**Short answer.** On 12 drafts neither version had been tested on, the new check caught 45 of 60 planted false statements. The old one
caught 30. It flagged 1 of 36 true statements or offers, against 10. It also raised more false alarms on the rest of the text. Fixes
made after the test bring them back to about the old level. One false statement in four still gets through.

## What was wrong

The first check asked one model for every claim without proof. It was scored on 9 false sentences and 5 true ones, which was
too few to show two things:

- most of what it flagged was an offer for the contract ("backups are encrypted"), which needs no proof;
- it missed a fact hidden in a right sentence, such as one extra certificate in a table cell.

## How it works now

1. **A first reader** gets numbered sentences and table cells, 60 at a time. It names the records each fact is about and lists every doubt.
2. **Code** compares the figures, technologies and certificates of each fact with those records, and adds what they do not hold.
3. **A second reader** sees only the doubts, without the first one's reasons. For each, it says whether the words are about the firm or
   only offered for this contract, and whether a record proves them.
4. **Code** keeps the facts about the firm without proof, and any work or partner its profile excludes. It drops what is never such a fact:
   the time someone gives the contract, the bare name of a person on record, and the buyer.

After a correction, only the passages that changed are read again.

## How it was measured

- **Known answers.** Recorded drafts were edited in known places. A false statement contradicts the records or appears in none. A trap is a
  true fact in other words, an offer, or something about the buyer.
- **Two sets.** 36 edits in 6 drafts were used to build the check. 96 edits in 12 other drafts (60 false, 36 traps) were used once.
- **Who wrote them.** A separate AI agent wrote the second set from the drafts and the records, without knowing how the check
  works. The check was committed (`cbb2762`) before the set was run. SHA-256 of the set, noted before any run:
  `a5390285a2392a9382ddf3b93dbf0c4f27cbe9d3b72122943fa07296c82e130b`. Nobody outside the project recorded it.
- **The rest of the text.** The 58 flags outside the edits, from both versions, were shuffled. Another AI agent labelled them right,
  debatable or wrong without knowing which version raised them (`results/claims/judged.json`). No person has checked its labels.

## Results on the unseen drafts

| | One reader (before) | Two readers, as frozen | With the fixes made after the test |
|---|---:|---:|---:|
| False statements caught | 30 of 60 | **45 of 60** | 45 of 60 |
| Traps flagged | 10 of 36 | **1 of 36** | 1 of 36 |
| Other flags: right, debatable, wrong | 1, 0, 9 | 4, 4, 46 | 4, 4, 15 |
| False alarms per draft | 1.6 | 3.9 | 1.3 |
| Cost per draft, list prices | $0.005 | $0.037 | $0.037 |

The new check caught 21 statements the old one missed, and missed 6 the old one caught.

| Kind of false statement | Before | Now |
|---|---:|---:|
| Wrong figure, year or duration | 4 of 8 | 8 of 8 |
| True of another project or person | 3 of 8 | 8 of 8 |
| Experience or clients no record shows | 2 of 7 | 6 of 7 |
| A person's certificate, skill or past | 2 of 8 | 5 of 8 |
| Certificate or its scope | 6 of 7 | 6 of 7 |
| Partner, hosting or supplies | 7 of 7 | 6 of 7 |
| Task or result added to a project | 3 of 8 | 3 of 8 |
| Tool, laboratory or site the firm does not have | 3 of 7 | 3 of 7 |

**The fixes.** Step 2 took "M21" and "2 days a week" for facts about a person, so code now skips them. Reading the 18 drafts of the app
again then showed two more faults: the buyer's name taken for an unknown partner, and team members flagged for being named. Code drops
those in step 4. The last column is therefore not an unseen result. It was worked out from the saved replies by
removing those flags, not by a new run.

## What still fails

- **Added tasks and results** (3 of 8), such as "production defects halved". The first reader often passes over them, and there is no figure
  for code to compare.
- **Things the firm does not own** (3 of 7). "Our accessibility laboratory" reads like something offered for the contract, and the
  second reader lets it go.
- **Planted errors are not natural ones.** They are short, one at a time, and written by a model.
- **The drafts in the app** were read again with this check: 26 flags in 18 drafts. They include real mistakes, such as a university
  platform said to run in a "sovereign cloud" when its record says AWS. Some are still about a role in the contract, which needs no proof.

## Run it

```bash
python -m tw.evals.claims                         # score the published runs, no model
python -m tw.evals.claims --run test --cap 0.50   # check again, paid
```
