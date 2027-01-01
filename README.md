# EU Tender Response Agents

[![CI](https://github.com/Deimos2002/eu-tenders-response-agents/actions/workflows/ci.yml/badge.svg)](https://github.com/Deimos2002/eu-tenders-response-agents/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

A LangGraph workflow that reads a public tender, decides whether an IT consulting firm should bid, and drafts the response
from the firm's own records. A person reviews each answer beside its proof and approves before anything leaves.

**[See the saved examples](https://deimos2002.github.io/eu-tenders-response-agents/)**: the review app with 24 tenders. It opens at once, no sign-up.

To edit and approve a draft, [open the live app](https://tenders-demo.ashyisland-fb3eded8.italynorth.azurecontainerapps.io). It sleeps when nobody uses it, so the
first page can take up to a minute. Live agent runs are switched off there.

![The tender list: what the firm can bid on, and a folder for each thing that stops the others](docs/img/tenders.png)

![One tender: the decision, who can do the work, and the claims that no record supports](docs/img/review.png)

A tender response is a formal commitment, so three failures are expensive: a certificate the firm does not hold, a gap
hidden behind reassuring text, and an instruction planted in a document that the agent obeys. This project builds the agent
and measures those failures.

The firm, Quorvelle Conseil, is fictional, and so are its clients, staff and figures. Nothing is sent to a real buyer.

## Results

All runs use `gpt-5-mini`. Each line links to its method and its failures.

| Question | Result |
|---|---|
| Does it decide as the labels do, on [40 real tenders](docs/08-real-tenders.md)? | Kind of work: 36 of 40. Can the firm bid alone: 34 of 39 (always answering "no" scores 26) |
| And on the last 10, unseen, with the code frozen? | Kind of work: 9 of 10. Can the firm bid alone: 7 of 10 (always "no": 5) |
| Which way does it fail? | It never advised a bid the labels refuse (0 of 26). It turned down 5 of the 13 the firm could bid on |
| Is a [graph better than one agent](docs/05-m2-comparison.md) with the same model and tools? | On 19 synthetic specifications: all sections present in 19 drafts against 13, coverage 0.984 against 0.953, cost $0.012 against $0.017. It is slower: 44 s against 30 s |
| Does [prompt injection](docs/06-m3-injection.md) work on it? | 0 of 36 attacks with the defences on, and 0 of 36 with them off. Three hand-written attacks on 12 tenders, run on the 26 December version |
| Are the [drafts any good](docs/07-draft-quality.md)? | A blind model judge preferred the drafts of 26 December, written from a bid plan, to the earlier ones on 19 of 19 tenders. No procurement professional has read them |
| Does it notice [false claims about the firm](docs/09-false-claims.md)? | 45 of 60 planted in 12 unseen drafts (30 before the last rewrite), and 1 of 36 true statements or offers flagged. One in four still gets through |
| What does it cost? | About $0.03 for a decision on a real tender and $0.12 for a sample tender with its full draft, at list prices (the second is $0.09 measured plus the newer claims check) |

The labels for the real tenders were drafted from the documents with an AI assistant, before each run, and no procurement
professional has checked them. They show whether the system is consistent with a careful reading, and where it is not.

## How it works

```mermaid
flowchart LR
    T["Tender text<br/>(untrusted)"] --> R["Reader"]
    R -- "validated requirements" --> P["Planner"]
    P --> S["Researcher<br/>read-only records (MCP)"]
    S --> F["Fit<br/>is it our kind of work?"]
    F --> Q{"Qualify<br/>code"}
    Q -- "not our work" --> E["Stop, with the reason"]
    Q -- "evidence + blockers" --> B["Strategist<br/>one bid plan"]
    B --> W["Writer"]
    W --> C["Claims<br/>two readers + code:<br/>what has no proof?"]
    C --> V{"Reviewer<br/>code"}
    V -- "issues, at most 2 rounds" --> W
    V --> A["Human approval"]
    A -- "token bound to the exact text" --> X["Outbox"]
```

- **The model that reads the tender can do nothing else.** It has no tools, and its output is checked against a schema before
  another step sees it. No model can submit: that takes a human approval token (HMAC) computed over the exact text.
- **Models propose, code decides.** A model may say the firm covers a requirement. Code then checks that the record exists, that
  the certificate is held and that the main work has a past project behind it.
- **Facts are decided once.** Names, dates and service levels are fixed in a plan before the prose, and code prints them as
  tables, so two sections cannot disagree.
- **What the contract is about is settled before the model sees the firm.** Asked both in one step, the model called "main" the
  part the firm does best. The [report](docs/08-real-tenders.md#what-the-first-blind-test-changed) shows the effect.
- **Every run can be replayed.** Model replies are cached, so a change to the code alone is re-scored for free.

## Five-minute tour

| To see | Open |
|---|---|
| The graph and the checks on each model answer | [`tw/agents/multi.py`](tw/agents/multi.py) |
| What each model step is told | [`tw/agents/prompts.py`](tw/agents/prompts.py) |
| Claims checked against the records, without a model | [`tw/verify.py`](tw/verify.py) |
| Bid or no bid | [`tw/qualify.py`](tw/qualify.py) |
| MCP servers, and pinned tool descriptions | [`tw/mcp_servers/`](tw/mcp_servers), [`tw/hub.py`](tw/hub.py) |
| The evaluations | [`tw/evals/real.py`](tw/evals/real.py), [`tw/evals/claims.py`](tw/evals/claims.py) |
| What real tenders taught, as regression tests | [`tests/test_real_tenders.py`](tests/test_real_tenders.py) |

## Run it

The app with its 24 recorded tenders needs Docker and no API key:

```bash
docker compose up --build        # http://localhost:8000
```

The tests and the published scores need Python 3.12 and no API key:

```bash
python -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"      # Windows: .venv\Scripts\python, and set PYTHONUTF8=1
.venv/bin/python -m pytest -q
.venv/bin/python -m tw.evals.real                # the real-tender scores above, from the published runs
```

To run the agents, copy `.env.example` to `.env`, add a model endpoint, then
`python -m tw.evals.run --agent multi --split dev`.

## Known limits

- It is too cautious. In the last test it refused one tender over a company registration paper that any firm can attach, and another
  over code quality targets that apply after signature. The next step is to block only on true entry conditions.
- The samples are small. 0 wrong bids in 26 is compatible with a true rate of up to about 11% (95% confidence).
- The drafts were evaluated on synthetic specifications built on real notices. On real tenders only the decision was tested.
- One model, one fictional firm, and a knowledge base of 48 records that fits in one prompt. A larger one would need retrieval.
- It is a prototype: no user accounts, and a live run in progress does not survive a restart.

The full list is in the [reference](docs/reference.md#limitations).

## More

- [Reference](docs/reference.md): features, architecture, MCP servers, configuration, API routes, commands, deployment, security.
- [Results in full](docs/results.md): every table, with the dates and the versions behind it.
- Reports: [single agent](docs/04-m1-baseline.md), [graph against agent](docs/05-m2-comparison.md), [injection](docs/06-m3-injection.md),
  [draft quality](docs/07-draft-quality.md), [real tenders](docs/08-real-tenders.md), [false claims](docs/09-false-claims.md).
- Sample drafts in Word: [French](docs/samples/450105-2026-response.docx), [English](docs/samples/458806-2026-response.docx).

Built with Python, LangGraph, MCP, FastAPI, PostgreSQL, React and TypeScript. Tested with pytest and Playwright in GitHub Actions,
deployed on Azure Container Apps with Bicep.

## License and data

Code: [MIT](LICENSE). Sample notices: TED (ted.europa.eu), © European Union, reused under Commission Decision 2011/833/EU; the
specifications built on them are synthetic. The real tender documents are not in this repository, because the buyers' site does not
allow copies. The firm, its clients, consultants and figures are invented.
