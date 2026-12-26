# 07: Are the drafts as good as a professional's?

26 December 2026, `gpt-5-mini` on Azure OpenAI. Code: `tw/evals/quality.py`, `tw/agents/bidplan.py`, `tw/buyer.py`.

The deterministic checks say whether a draft is true and complete. They gave the drafts published before this work a
perfect score, although a buyer would have marked them down. This page is about the other question: how many points would
an evaluation committee give, and can this system still gain any?

**Short answer.** Much better than before, and at a plateau for this system. The work stopped when two attempts in a row
brought nothing, on two sets of drafts. On 19 tenders never used for tuning, a blind model judge then preferred the new draft
19 times out of 19, and the mean mark went from 2.92 to 3.76 out of 5. This does not prove a professional's level: no
procurement professional read the drafts.

## What a professional response contains

No complete, real, published response to an IT services tender was found: winning bids are confidential. The grid comes
from what buyers and their advisers say they score:

- French guidance on the *mémoire technique*: the mark depends on how the bid answers the sub-criteria on organisation,
  method, means, risks, quality and environment, and a response that is too general loses points
  ([marche-public.fr](https://www.marche-public.fr/contrats-publics/memoire-technique-jp-ta-paris-2328772-generaliste.htm)).
  Named staff with their role are expected
  ([same site](https://www.marche-public.fr/memoire-technique-moyens-humains.htm)).
- A guide by people who scored bids on the buyer's side: follow the buyer's sub-criteria in order, write about this site,
  this calendar and these constraints ([Qualisatis](https://qualisatis.com/memoire-technique-appel-doffres/)).
- A public 0 to 5 scale, where 5 exceeds the need with evidence and added value
  ([New Zealand government procurement](https://www.procurement.govt.nz/guides/guide-to-procurement/plan-your-procurement/evaluation-methodology/)).

That gives nine criteria: understanding of the need, answers, method, team, schedule, commitments, proof, quality and
risks, clarity.

Read against that grid, the earlier drafts were short (about 1,150 words) and correct, but general: no dated schedule, no
service levels, a team described in prose, no deliverables table, no risks specific to the contract.

## How it was measured

- **Blind comparison.** A model reads two drafts of the same tender without knowing which is which, in both orders. A
  version wins a tender only when both orders agree. The margin is the average advantage over the nine criteria, from
  -1 to +1.
- **Is the judge worth believing?** The five drafts of version 11 were damaged on purpose in three ways:

  | Damage | The judge preferred the original | Mean margin of the damaged draft |
  |---|---:|---:|
  | References removed, longest section cut in half | 5 / 5 | -0.76 |
  | Invented facts added (headcount, data centre, ISO 14001, a client) | 5 / 5 | -0.48 |
  | The same filler paragraph added to every section | 0 / 5, 5 ties | -0.19 |

  It sees real damage every time. It does not reward length, but calls light padding a tie: small differences escape it.
- **Position.** Models are known to favour one position when drafts are close
  ([arXiv 2604.23178](https://arxiv.org/html/2604.23178v1), [IJCNLP 2025](https://aclanthology.org/2025.ijcnlp-long.18.pdf)).
  This one did too at low reasoning effort (13 of 14 answers were "A"), which is why every pair is judged in both orders
  and why comparisons from version 4 on use medium effort. `gpt-4.1-mini` answered "A" every time and was dropped.
- **Noise.** Version 11 was written twice from nothing and compared with itself. The second set "won" 1 tender, tied 4,
  with a margin of +0.15. So on five tenders, one win and a margin of 0.15 can be luck, and most single steps in the
  table below are not proof on their own. The proof is the comparison of the first and last versions on the 19 test
  tenders.
- **Tuned on 5 practice tenders only.** The 19 test tenders were generated once, at the end, with the frozen version.
- **Stopping rule, set before the work began:** stop when two attempts in a row do not win the blind comparison. A
  version that answers fewer requirements is refused whatever its marks.

## Every attempt

Five practice tenders. "W-L-T" is wins, losses and ties against the version in the third column.

| Version | What changed | Against | W-L-T | Margin | Cost per draft | Kept |
|---|---|---|---:|---:|---:|---|
| v0 | Published before this work | | | | $0.017 | |
| v1 | Brief and outline rewritten from the guidance above | v0 | 5-0-0 (low effort) | | $0.035 | yes |
| v2 | Ten house standards added to the knowledge base | v1 | 1-1-3 (low effort) | | $0.036 | yes, for the facts |
| v3 | One bid plan first, its tables printed by code | v1 | 1-0-4 (low effort) | | $0.038 | yes |
| v4 | More writing rules (concrete detail, plain style) | v3 | 0-2-3 | -0.29 | $0.039 | **no** |
| v5 | Better inputs, more reasoning for the plan | v3 | 1-1-3 | -0.01 | $0.047 | yes: no open issue left |
| v6 | A critic model that asks for corrections | v5 | 0-0-5 | -0.09 | $0.068 | **no** |
| v7 | Figures limited to approved ones, wording clean-ups | v5 | 1-0-3 (one draft lost) | +0.08 | $0.049 | yes |
| v7 + critic | The critic again, on a better base | v7 | 1-0-3 | +0.04 | $0.070 | **no**: answers lost, +43 % cost |
| v10 | Wording with one right answer settled by code | v7 | 1-0-3 | +0.22 | $0.045 | yes |
| v10, writer at medium effort | More reasoning for the writer | v10 | 0-1-4 | -0.09 | $0.047 | **no** |
| v11 | Layout and wording clean-ups by code | | not judged alone | | $0.036 | yes |
| v12 | Plan at high reasoning effort | v11 | 1-0-4 | +0.39 | $0.070 | tested again below |
| v13 | Blank table cells fixed | | not judged alone | | $0.035 | yes |
| v14 | v13 with the plan at high effort | v13 | 0-0-5 | +0.19 | $0.077 | **yes**, after the test below |
| v15 | v14 with a second look at the plan | v14 | 0-1-4 | -0.11 | $0.085 | **no** |
| v16 | v14 with the writer at medium effort | v14 | 0-1-4 | -0.06 | $0.077 | **no** |

v8 and v9 were drafted, showed layout faults and were replaced by v10 without being judged.

### Is the plateau real?

v14 won no tender against v13, and its margin was close to the noise. So both versions were written a second time from
nothing and compared in the four possible ways:

| Plan at high effort against medium | W-L-T | Margin |
|---|---:|---:|
| First set against first set | 1-0-4 | +0.28 |
| Second against second | 3-0-1 | +0.48 |
| Second high against first medium | 2-1-1 | +0.30 |
| First high against second medium | 3-0-2 | +0.45 |
| **All** | **9-1-8** | **+0.38** |
| Noise: medium against medium | 0-1-4 | -0.10 |
| Noise: high against high | 0-0-4 | +0.06 |

High effort is better, for twice the price, and it was kept. These 18 comparisons share the same 19 drafts, so they are
not 18 independent results. The first row judges the drafts of v13 and v14 after one more clean-up, which is why it
differs from the table above.

The two ideas tried on top of it did not win. They were judged again against the second set and lost again: the second look
at the plan 0-1-3 (-0.24), the writer at medium effort 0-1-3 (-0.20). **Two attempts in a row without a gain, on two sets
of drafts: that is the stopping rule.**

The second set also showed two faults that no comparison would have found. One draft was lost because the model spent its
whole allowance thinking about the plan; it is now asked again with less effort. In another, the researcher left out a
requirement, which turned a skill the firm has into a no-go; it is now asked for what it left out. Both have a test. The
comparisons with the second set were made before that: the lost draft is missing from them (18 pairs, not 20) and the other
one is a requirement short.

### Marks out of 5

The same judge also marked each draft on its own, on the nine criteria (five practice tenders):

| | Before (v0) | Published |
|---|---:|---:|
| Mean mark | 3.04 | 4.00 |
| Understanding of the need | 2.0 | 4.2 |
| Requirements fully answered | 25 / 40 | 34 / 40 |
| Invented facts found by the judge | 0 | 1 |

What it still holds against the new drafts is mostly what the fictional firm does not have: its own hosting, cover around
the clock, ISO 14001, a named data protection officer. A better text cannot fix those.

### Against a reference written by hand

Between versions 2 and 3, Claude wrote a careful response to two practice tenders, one French and one English, from the
same records and under the same rules. It is a stand-in for a professional answer, not one: no bid manager took
part.

Against those two, the published drafts score 2-0-0 (wins, losses, ties; margin +0.80). That says they reach what the same
rules and records allow when a stronger model writes with care. It says little about a real bid team, on two tenders.

## What changed in the system

- **A bid plan before the prose.** A new step, the strategist, decides the team, dates, deliverables, risks and service
  levels once. Code prints them as tables and the writer explains them, so a date cannot differ between two sections.
- **Ten house standards in the knowledge base** (`MET-010` to `MET-019`): support hours, service levels, taking over a
  service, quality control, risks, end of contract. Without them the writer could only be vague or invent. The firm is
  fictional and so are these commitments: a real firm must replace them with its own. References and job titles also
  have a fixed French wording. **Part of the gain comes from these records, not from the agents.**
- **Figures come from approved sources only:** the records, the tender or the plan.
- **Corrections by paragraph**, refused when they bring in a new fault.
- **Wording settled by code** when it has one right answer: internal ids, English terms with a French equivalent, titles,
  lists, tables printed twice. On the drafts these rules were written from, open issues went from 13 to about 1. Drafts
  written again from nothing needed up to two corrections, so expect the higher cost, not the best one.
- **Word export:** A4, page numbers, table headers repeated on each page, column widths fitted to their text.

Reading the exported pages found what neither the checks nor the judge had noticed:

- The "responsible" column was blank in 2 of 5 drafts of v10 and v11, because of a clean-up rule. Fixed, with a test. It
  was present on both sides of the comparisons between v10, v11 and v12, and on v10's side only against v7.
- **In 9 of the 24 final drafts, tables sat in the wrong place.** When the writer forgets a table's marker, code printed it
  at the end of the section: one draft had five tables in a row under an empty heading. They now go under their own heading.
  Other faults of the same kind, one draft each: requirement ids used as headings, bold text opened before a table and closed
  after it, "this proposal deliverable table". All are fixed by code, with tests; no prompt changed.
- **Two of the 19 test drafts promised a certified partner for a 24/7 security centre.** The records list no such partner. The
  cause was a rule of this system: "what the firm does not do is done by a partner". The judge found it; the checks only knew
  about certifications. A service the firm does not do, and that blocks the bid, is now kept out of the plan and of the
  prose, with a test. Both drafts were written again.
- The judge's own tool called an answer "absent" when its quote was not in the draft word for word, which happens with text
  taken from a table. It now keeps the judge's verdict and counts those quotes apart.
- The review app broke words inside table cells. Its style sheet now keeps them whole.
- The two section writers run at the same time and shared one database connection for the response cache, which could lose
  an answer. Fixed with a lock, with a test that failed before.

## The 19 test tenders

Generated once with the frozen version, then compared blind with the drafts published before:

| | Before | Frozen version | Published version |
|---|---:|---:|---:|
| Blind comparisons against "before" (W-L-T) | | 19-0-0 | 19-0-0 |
| Margin | | +0.98 | +0.98 |
| Mean mark out of 5 | 2.92 | 3.72 | 3.76 |
| Requirements fully answered | 78 / 118 | 79 / 118 | 76 / 118 |
| Invented facts found by the judge | 8 | 4 | 3 |

- **The number of requirements fully answered did not improve.** The gain is in understanding the need (2.2 to 3.7), the method
  (2.6 to 3.9), the schedule (2.9 to 3.9) and risks (2.9 to 3.8). Proof went from 3.3 to 3.6: it depends on the firm's records.
- **The published version includes the fixes described above,** made after reading these drafts, so only the frozen column is a
  strictly unseen test.
- **Honesty costs marks.** Of the 16 drafts that changed after the freeze, 14 tie with the frozen version and 2 lose. Those two
  are the ones that promised a security partner. When marking them, the judge listed that promise as unsupported by the
  records; when comparing, it still preferred the drafts that made it.

## What this does not show

- **A plateau for this system, not a limit in general.** It holds for this model, this knowledge base, this grid and this
  judge. A stronger model or a real firm's records could do better; no stronger model was tried.
- **The judge is a model of the same family as the writer.** No procurement professional has read these drafts.
- **Small samples:** 5 practice tenders for each step, 2 reference responses.
- The specifications are synthetic, so they are shorter and more regular than real ones.
- A draft remains a draft: prices, signatures, real CVs and the choice to bid stay with a person.
