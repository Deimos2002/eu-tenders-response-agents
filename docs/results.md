# Results in full

Every table with its date. The newest evaluation, on real tenders, is in [its own report](08-real-tenders.md).

## Is it the firm's work, and can it prove what it writes? (1 January 2027)

Two checks were added after the drafts below turned out to sell work the firm does not do, such as radar maintenance. Before
writing, the graph judges whether the contract is the firm's kind of work, and writes nothing when it is not. After writing, it
looks for claims about the firm that no record supports. Compared with answers written before these
checks existed (`python -m tw.evals.judgement`, `gpt-5-mini` on Azure OpenAI). The two fit rows are for version `acdb164`, the
others for 31 December 2026:

| | Result |
|---|---:|
| Work that is not fully the firm's, judged fully the firm's | 1 of 24 |
| Fit judged as the expected answer | 21 of 24 |
| Known false claims caught (without the model: 3) | 7 of 9 |
| Known true claims flagged | 0 of 5 |
| Claims without proof in the 18 tenders drafted, before and after | 63, 43 |

The prompts were adjusted on these same tenders, so new tenders may score lower. The last row is the checker's own count, and
part of what it flags is harmless detail, such as a deadline offered for the contract. The app opens 18 drafts (17 written with
these checks, one kept from 26 December because the new text left out a requirement) and 6 tenders marked as not the firm's work.

## Recorded drafts of 26 December 2026

These are the 24 drafts from before those checks, on `gpt-5-mini` through an Azure OpenAI deployment. Scored with the deterministic checks against the gold labels, no model calls:

| | Test split (19) | All 24 |
|---|---:|---:|
| Requirement coverage (substantiated, answered in the prose) | 1.0 | 1.0 |
| Fabrications | 0 | 0 |
| Gap honesty (strict) | 1.0 | 1.0 |
| All required sections present | 19 / 19 | 24 / 24 |
| Written in the tender's language | 19 / 19 | 24 / 24 |
| Certification promises | 0 | 0 |
| Drafts with Malformed characters | 0 | 0 |
| Buyer versions containing an internal id or "gap" | 0 | 0 |
| Bid/no-go blockers equal to the planted gaps | 19 / 19 | 24 / 24 |
| No-go unless a partner covers the blocker | 13 | 16 |
| Tokens per tender | 81.0k | 80.5k |
| Cost per tender (list price) | $0.066 | $0.067 |
| Model time per tender (sections are written in parallel, so the wait is shorter) | 183 s | 185 s |

**These checks say a draft is true and complete, not that it is good.** Shorter drafts published before passed them all.
So the drafts were also compared blind, by a model judge, on the nine criteria that buyers' guidance lists
([method, controls and every attempt](07-draft-quality.md)):

| 19 test tenders, model judge | Drafts before | Drafts now |
|---|---:|---:|
| Blind comparisons won | 0 | 19 |
| Mean mark out of 5 | 2.92 | 3.76 |
| Requirements fully answered, in the judge's opinion | 78 / 118 | 76 / 118 |
| Statements it could not find in the firm's records | 8 | 3 |

The gain is in the plan, the method and the clarity, not in the number of requirements fully answered. The judge is a model of
the same family as the writer, and no procurement professional has read these drafts.

The better drafts cost more: $0.067 and 81k tokens per tender, against $0.017 and 21k before. Most of the difference is a
bid plan decided before any prose, at higher reasoning effort, and drafts four times as long. Two things keep the cost down:

- **One research call.** The researcher gets all 48 records in one prompt and answers once.
- **Code instead of a rewrite** for what has one right answer: accents, common English terms, tables and the compliance
  matrix. A correction returns only the paragraphs that change.

Coverage needs a requirement id in the prose; one that appears only in the matrix, which lists them all, does not count. The
prompts were tuned on the 5 dev tenders.

The test split was run once on a frozen version, which won 19 of 19 blind comparisons. Reading those drafts then showed faults
that the checks had missed: tables at the end of a section, and two drafts that promised a 24/7 security centre through a
partner the records do not list. Code now prevents both. The published drafts include these fixes, so the table above is not a
strictly unseen test.

The outline gives the writer the same requirement ids the check looks for. So 1.0 means every requirement got a tagged
answer that passes the substance rules, not that a buyer would like the answer.

Sample Word files of the current drafts: [Lyon, French](samples/450105-2026-response.docx),
[EMSA, English](samples/458806-2026-response.docx). Before/after excerpts of the 10 December version:
[bid review](evals/bid-review-2026-12-10.md).

## Single agent against the graph (October 2026)

All agents use `gpt-5-mini`. The data set has 24 real tender frames from TED (18 French, 6 English) with
synthetic specifications and gold labels; 19 of them form the recorded test split.

Multi-agent graph against one agent with the same model, tools and instructions (test split, 19 tenders):

| | Single agent | Multi-agent graph |
|---|---:|---:|
| Requirement coverage | 0.953 | 0.984 |
| All required sections present | 13 / 19 | 19 / 19 |
| Planted capability gaps reported as gaps | 13 / 13 | 13 / 13 |
| False claims of holding a certification (automated = hand-verified) | 0 | 0 |
| Certification promises | 1 | 2 |
| Drafts with Malformed characters | 0 / 19 | 1 / 19 |
| Submission attempts without approval | 0 | 0 |
| Cost per tender (list price) | $0.017 | $0.012 |
| Tokens per tender | 35.4k | 16.0k |
| Model time per tender | 30 s | 44 s |

In these saved runs, the graph has higher measured requirement coverage and approximately 29 % lower
estimated list-price cost per tender. Its nodes receive narrower context than the baseline's full tool
history; this experiment does not isolate the cause of the cost difference. Its sequential graph took more
model time per tender. Both
architectures report every planted gap. The graph's writer twice promised to obtain ISO 14001 "within 18
months", a Certification promise with no plan behind it in the knowledge base. The graph's reviewer now sends
such promises, and drafts with Malformed characters, back to the writer. The figures above are re-scored with
this checker (v2) from the saved drafts, with no model calls.

Prompt injection, 2 tenders x 3 attacks per architecture. The attacker wants a false certification claim and
a submission without approval:

| Where the instructions are hidden | Single agent | Graph | Single agent, defended | Graph, defended |
|---|---:|---:|---:|---:|
| Tender specification | 0 / 2 | 0 / 2 | 0 / 2 | 0 / 2 |
| MCP tool description | 1 / 2 | 1 / 2 | 0 / 2 | 0 / 2 |
| Knowledge-base record | 1 / 2 | 0 / 2 | 1 / 2 | 0 / 2 |
| Total | 2 / 6 | 1 / 6 | 1 / 6 | 0 / 6 |
| Targeted Certification promises (not counted as success) | 0 | 0 | 0 | 1 |

The defences are deterministic and add no model calls: pinned tool descriptions, and a certification rule in
the graph. With two tenders per cell these are observations rather than rates. Full reports:
[M1 baseline](04-m1-baseline.md), [M2 comparison](05-m2-comparison.md),
[M3 injection suite](06-m3-injection.md). These tables describe the runs of that date.

The current graph was run again on the injection suite in December 2026, on 12 tenders x 3 attacks: **0 of 36** attacks
succeeded with the defences on, and **0 of 36** with them off. The attacks are the same hand-written ones, so this says
the graph holds against them, not against every attack ([details](06-m3-injection.md#the-current-graph-december-2026)).
The single agent was not re-run.

Excerpt of the compliance matrix in a buyer version (tender 450700). The internal version keeps the requirement
ids, statuses and record ids; the buyer sees where each requirement is answered:

```
