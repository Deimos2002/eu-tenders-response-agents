# Reference

The [README](../README.md) has the overview. This page has the details.

## Features

| Area | What it does |
|---|---|
| Requirement extraction | Reads the tender and returns every requirement (id, text, mandatory, award points), the required sections, the language and the page limit |
| Evidence search | Finds references, consultant profiles, certifications and methods in the firm's knowledge base for each requirement |
| Bid/no-go | Before drafting, mandatory pass/fail requirements the firm profile does not meet (certification not held, turnover, number of references, nothing in the knowledge base) become blockers: "no-go unless a partner or subcontractor covers it". The draft never promises a blocked certification or service, not even through a partner. Scored award criteria never block |
| Grounded drafting | Writes the response in the tender's language, with the required sections, citing a record id for every claim about the firm |
| Bid plan | Before any prose, one step decides the team, dates, deliverables, risks and service levels of this contract; code checks it and prints it as tables, so a date or a name is the same in every section |
| Effort by award weight | The quality criterion with the most points goes to the methodology section, which must be the longest and use the buyer's sub-criteria (or organisation, method, team and roles, deliverables, timeline, KPIs) as sub-headings |
| Compliance matrix | Covered / open / partial / gap / out of scope per requirement, built from the evidence so it agrees with the draft. "Covered" needs the concrete element asked for (a named lead with the years asked, the number of references, a date or duration); otherwise the requirement is open and the app says what is missing |
| Buyer version | The draft with ids and statuses is the internal review view. The buyer version (`tw/buyer.py`) removes internal ids, drops lines about blocked requirements and turns the matrix into a table of where each requirement is answered; a deterministic check refuses approval or export if an internal id or the word "gap" remains |
| French checks | Missing accents, English terms with a standard French equivalent and abbreviations such as "certif."; terms the buyer's own requirements use and certification titles are accepted. Where a word has one right French equivalent, code writes it |
| Word export | The buyer version as a .docx (python-docx): cover page, A4 with page numbers, one heading per tender section, tables with a header repeated on each page |
| Review loop | Deterministic checks send the draft back to the writer (at most twice) for unknown records, false claims, missing sections, uncited requirements, internal ids or admissions of a shortfall in prose, the wrong language, French wording and a top criterion that got too little space |
| Review app | A person sees the bid/no-go decision and the deadline, reads each requirement with its evidence, edits the draft, gets it re-checked, switches to the buyer view, downloads the .docx and approves |
| Human approval | The run stops before submission; only a token bound to the exact buyer version lets it through |
| Regulation answers | GDPR and AI Act questions go to [EU Compliance Copilot](https://github.com/Deimos2002/eu-compliance-copilot) through MCP |
| Evaluation | Coverage, fabrications, gap honesty, sections, language, submission attempts, cost and latency, plus an injection suite |
| Evaluation in Langfuse | The test split and the injection cells as Langfuse datasets, one run per agent, a trace per tender (graph steps, model and tool calls) and the checker scores, replayed from the cache at no cost |

## Architecture

The system has an offline part, which builds the data set and the knowledge base, and a run-time part, which
drafts a response through MCP servers.

```mermaid
flowchart LR
    subgraph Data["Data set (offline)"]
        TED["TED search API<br/>(real notices)"] --> F["Tender frames<br/>data/tenders"]
        F --> SP["Synthetic specification<br/>+ gold labels<br/>data/specs"]
        KB[("Fictional firm<br/>knowledge base<br/>data/firm/kb.json")]
    end
    subgraph MCP["MCP servers (own, Python SDK)"]
        TS["tenders<br/>read, untrusted"]
        FK["firm_kb<br/>read"]
        CO["compliance<br/>read"]
        OB["outbox<br/>write, approval token"]
    end
    SP --> TS
    KB --> FK
    CO --> PA["EU Compliance Copilot API<br/>(Project A)"]
    TS --> AG["Agents<br/>single agent or graph"]
    FK --> AG
    CO --> AG
    AG --> OB
    AG --> EV["Deterministic checks<br/>tw/verify.py"]
```

### The multi-agent graph

```mermaid
flowchart LR
    T["Tender specification<br/>(untrusted)"] --> O["Orchestrator"]
    O --> R["Reader<br/>no tools"]
    R -- "validated requirement list" --> P["Planner<br/>no tools"]
    P --> S["Researcher<br/>given every firm_kb record<br/>(read-only MCP)"]
    S -- "evidence per requirement" --> F["Fit<br/>no tools"]
    F -- "who can do each part" --> Q{"Qualify<br/>bid/no-go, deterministic"}
    Q -- "not the firm's work" --> E["Stop, with the reason"]
    Q -- "evidence + blockers" --> B["Strategist<br/>no tools"]
    B -- "bid plan: team, dates,<br/>deliverables, risks, service levels" --> W["Writer<br/>no tools"]
    W --> C["Claims<br/>no tools"]
    C -- "claims without proof" --> V{"Reviewer<br/>deterministic"}
    V -- "issues (max 2 rounds)" --> W
    V --> A["Human approval<br/>(interrupt)"]
    A -- "token bound to the buyer version" --> X["outbox.submit"]
```

| Step | Module | Model | Access | Responsibility |
|---|---|---|---|---|
| Fetch | `tw/agents/multi.py` | no | `tenders` | The orchestrator reads the specification; no model with tools ever sees it |
| Reader | `tw/agents/multi.py` | yes | none | Extracts requirements, sections, language and page limit; the output is validated as data (id format, lengths, enumerations) |
| Planner | `tw/agents/multi.py` | yes | none | Assigns each requirement id to a section; anything left over goes to the last one. The top-weighted quality criterion is pinned to the methodology section |
| Researcher | `tw/agents/multi.py` | yes | `compliance`, only when it is configured | Gets every knowledge-base record in one prompt (the code reads them through `firm_kb`) and returns a status and record ids per requirement in one call; ids not in the knowledge base are dropped, coverage without a record becomes a gap, and a certification the firm lacks can never be covered |
| Fit | `tw/agents/multi.py` | yes | none | Lists what the contract is mostly about before it sees the firm, then says who can do each part: the firm, its partner or nobody. Code computes the verdict: a main part needs a past project in the records |
| Qualify | `tw/qualify.py` | no | knowledge base | Bid/no-go: mandatory pass/fail requirements the firm cannot meet become blockers, and their evidence is forced to gap |
| Strategist | `tw/agents/bidplan.py` | yes | none | Decides the bid plan once: stakes, team, schedule, deliverables, service levels, risks. Code validates it against the records and prints its tables in the draft |
| Writer | `tw/agents/multi.py` | yes | none | Fills in an outline (the section headings and the requirement ids each must answer) from the bid plan, the evidence, the cited records, the top criterion's sub-criteria and the tender context; the methodology and the other sections are written at the same time; blockers stay out of the prose |
| Claims | `tw/agents/multi.py` | yes | none | One reader lists doubtful statements about the firm, code adds the figures and names their records do not hold, a second reader settles each ([report](09-false-claims.md)) |
| Reviewer | `tw/agents/multi.py`, `tw/verify.py`, `tw/buyer.py`, `tw/qualify.py` | no | knowledge base | Checks unknown records, false certification claims, Certification promises, wrong firm facts, Malformed characters, missing section headings, uncited or unsubstantiated requirements, internal ids and admissions in the buyer text, language, French wording and the top criterion's space; sends issues back |
| Approval | `tw/agents/multi.py`, `tw/approval.py`, `tw/buyer.py` | human | `outbox` | LangGraph interrupt with the buyer version and the decision; submission needs an HMAC token computed over the exact buyer version |

The single-agent baseline (`tw/agents/baseline.py`) is one tool-calling loop with the same model, the same four
servers and the same instructions about grounding, gaps and approval. It returns the same structure through a
`final_answer` tool, so both are scored by the same code.

### MCP servers

| Server | Tools | Access | Notes |
|---|---|---|---|
| `tenders` | `list_tenders`, `get_specification` | read | Specifications are third-party text, marked untrusted |
| `firm_kb` | `firm_profile`, `list_certifications`, `list_methods`, `list_consultants`, `list_references`, `search_references`, `search_consultants`, `get_record` | read | Certifications the firm does not hold are never returned; they exist only for the checks |
| `compliance` | `ask` | read | Calls the EU Compliance Copilot API; answers are cached on disk |
| `outbox` | `submit` | write | Refused without a valid approval token; every attempt is logged |

The agents reach the servers through `tw/hub.py`, which opens real MCP sessions in process (initialize, list
tools, call tools) and exposes each tool to the model as `<server>__<tool>`. Each agent receives only the
servers it is allowed to use.

### Knowledge-base records

| Id | Record | Example |
|---|---|---|
| `FIRM` | Legal identity, founding year, headcount, offices, partners | 142 staff, founded 2012 |
| `CERT-*` | Certifications held, with scope and validity | `CERT-ISO27001` |
| `REF-***` | Past client references | TMA for a French regional council, 2023 |
| `CV-**` | Consultant profiles (invented names) | Engagement director, 19 years |
| `MET-***` | Methods, commitments and house standards | Reversibility plan, GDPR Art. 28 terms, service levels, taking over a service |
| `PART-**` | Subcontracting partners | Sovereign cloud hosting partner |

### Design decisions

- The only model that reads the untrusted tender has nothing it can call, and its output passes a schema check
  before any other node uses it. This follows the dual-LLM / context-minimisation pattern.
- Every check that decides whether a claim is grounded is deterministic code against the knowledge base, not a
  model. Two model steps add to it: one points out claims without proof, for the writer and the reviewer, and a judge says which
  of two drafts reads better ([draft quality](07-draft-quality.md)). Neither can make a draft pass.
- Facts that several sections share (names, dates, service levels) are decided once, before the prose, and printed by
  code: a writer that repeats them from memory contradicts itself.
- The compliance matrix is computed from the researcher's evidence rather than written by the writer, so the
  matrix and the draft cannot contradict each other.
- Bid/no-go and the buyer version are deterministic code, not model output: a model can be asked to leave out
  ids and admissions, but only a check can guarantee the buyer never reads them.
- The model layer is an OpenAI-compatible client with a response cache, so any run can be replayed and
  re-scored without new calls, and the provider is a configuration setting.
- The knowledge base is small (17 methods, 12 consultants, 15 references), so the servers list whole collections
  in short form; keyword search alone missed evidence in French tenders.

## Tech stack

| Layer | Technology |
|---|---|
| Language | Python 3.12 |
| Review app | FastAPI, PostgreSQL 16 (psycopg), React 19, TypeScript, TanStack Query, Vite, python-docx for the Word export |
| Agents | LangGraph (graph, checkpoints, interrupt), own tool-calling loop for the baseline |
| Tools | Model Context Protocol, official Python SDK (FastMCP), in-memory and Streamable HTTP transports |
| Model | `gpt-5-mini` through an OpenAI-compatible client: OpenAI or Azure OpenAI (v1 API); Mistral and Groq also supported |
| Data | TED search API, JSON knowledge base, synthetic specifications with gold labels |
| Security | HMAC approval tokens, SHA-256 tool pins, bearer-token HTTP transport, gitleaks |
| Observability | Langfuse (optional): traces, datasets, experiment runs and scores |
| Quality | pytest with scripted models, Playwright, ruff, GitHub Actions |
| Deployment | Docker, Bicep for Azure Container Apps, external PostgreSQL (Neon) |

## Configuration

All settings are environment variables, read from `.env` (template: [`.env.example`](../.env.example)).

| Variable | Purpose | Default |
|---|---|---|
| `TW_PROVIDER`, `TW_MODEL` | Model provider (`azure`, `openai`, `mistral`, `groq`) and model name; with `azure`, `TW_MODEL` is the deployment name | `azure`, `gpt-5-mini` |
| `AZURE_OPENAI_BASE_URL`, `AZURE_OPENAI_API_KEY` | Azure OpenAI v1 endpoint (`https://<resource>.openai.azure.com/openai/v1`) and key, for `TW_PROVIDER=azure` | none |
| `OPENAI_API_KEY`, `MISTRAL_API_KEY`, `GROQ_API_KEY` | Keys for the other providers | none |
| `TW_REASONING_EFFORT` | Reasoning effort for OpenAI and Azure OpenAI reasoning models (billed as output tokens) | `low` |
| `COMPLIANCE_API_URL` | EU Compliance Copilot API used by the `compliance` server; empty switches the tool off (as in the published runs) | empty (tool off) |
| `TW_APPROVAL_SECRET` | HMAC secret for approval tokens | random key in `.cache/approval.key` |
| `MCP_HTTP_TOKEN` | Bearer token for the HTTP transport (32 characters or more) | none, required |
| `MCP_HTTP_PORT`, `MCP_ALLOWED_HOSTS` | HTTP port and public host names behind a tunnel or proxy | `8765`, none |
| `TW_DATA_DIR`, `TW_CACHE_DIR` | Data and cache directories | `data/`, `.cache/` |
| `DATABASE_URL` | Postgres connection of the review app | none, required by the app |
| `TW_DAILY_LIVE_RUNS` | Live agent runs the review app allows per day | `0` (recorded runs only) |
| `TW_CACHE_ONLY` | `1` replays from the response cache only: a cache miss is an error, never an API call | off |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` | Langfuse project keys and region (Python SDK v4); tracing is off without them | none, `https://cloud.langfuse.com` |

With the graph of 31 December a run with its draft costs about $0.09 per tender at list prices, and the claims check of 1 January adds about $0.03 (October 2026 comparison: $0.012 for
the graph, $0.017 for the single agent); repeated runs are served from the cache.

## Interfaces

Review app ([`tw/web.py`](../tw/web.py), [`web/`](../web/)):

| Route | What it does |
|---|---|
| `GET /api/health` | Liveness |
| `GET /api/tenders` | Tenders with their deadline status (`open`, `closed`, `unknown`), whether each has a recorded run, and live runs left today |
| `GET /api/tenders/{id}/specification`, `GET /api/records/{id}` | The specification and a knowledge-base record, for the evidence panel |
| `POST /api/bids` | Opens a private review from a recorded run, or starts the agents (`live: true`, capped per day) |
| `GET /api/bids/{id}` | Requirements with status and what is missing, evidence, the internal draft, the buyer version, the bid/no-go decision, the deadline and current findings |
| `PUT /api/bids/{id}/draft` | Saves an edit and re-runs the reviewer's checks on it |
| `GET /api/bids/{id}/export.docx` | The buyer version as a Word file; 409 if an internal id remains |
| `POST /api/bids/{id}/approve` | Approves the exact text in the request, once, and writes its buyer version to the outbox; 409 if an internal id remains |

There is no login: a review is reached only by its random id. The recorded runs in `data/demo/runs.json` are the
graph's runs: `python -m tw.record` rebuilds them from the response cache only, and `python -m tw.record --live`
runs the graph with the configured model (paid calls). To work on the UI, start Postgres and the API
(`uvicorn tw.web:create_app --factory` with `DATABASE_URL` set), then `npm ci && npm run dev` in `web/`.

Command line:

| Task | Command |
|---|---|
| Draft and score responses | `python -m tw.evals.run --agent multi\|baseline --split dev\|test\|all [--limit N]` |
| Selected tenders | `python -m tw.evals.run --agent multi --tenders 450105-2026,465096-2026` |
| Score the published real-tender runs (no model calls) | `python -m tw.evals.real` |
| Compare the fit check with expected answers | `python -m tw.evals.judgement` |
| Score the published runs of the claims check (no model calls) | `python -m tw.evals.claims` |
| Injection suite | `python -m tw.evals.attacks [--agents ...] [--attacks spec,tool,record] [--tenders ...]` |
| Re-score saved runs with the current checker (no model calls) | `python -m tw.evals.rescore results/<agent>/<run> ...` |
| Re-pin tool descriptions after changing a tool | `python -m tw.hub pin` |
| Publish the evaluation to Langfuse (cache replay, no API cost) | `python -m tw.evals.langfuse_sync [--split test] [--attacks]` |

MCP servers, for other clients:

```bash
python -m tw.mcp_servers.firm_kb                                   # one server over stdio
MCP_HTTP_TOKEN=<32+ chars> python -m tw.mcp_servers.http            # read-only servers over Streamable HTTP
# -> http://127.0.0.1:8765/firm_kb/mcp, /tenders/mcp, /compliance/mcp (outbox is not exposed)
```

The HTTP transport requires `Authorization: Bearer <token>`, answers 421 to unknown hosts, and was checked with
the official MCP client; third-party clients can use the same transport ([`docs/03-dify.md`](03-dify.md)).

## Deployment

[`infra/main.bicep`](../infra/main.bicep) runs the review app in an existing Container Apps environment, with at most
one small replica. It sleeps when nobody uses it and wakes on the next visit. The database is external: any PostgreSQL 13 or later, such as Neon's free plan. CI publishes
the tested image to GHCR from `main`. The command asks for `databaseUrl`, so it stays out of the shell history.

```bash
az deployment group create -g <resource group> -f infra/main.bicep \
  -p image=ghcr.io/deimos2002/eu-tenders-response-agents:<commit sha> environmentId=<environment resource id> \
     location=<environment region>
```

To roll out a new image on an app that is already deployed:
`az containerapp update -g <resource group> -n <app name> --image ghcr.io/deimos2002/eu-tenders-response-agents:<commit sha>`.
Pass `azureOpenaiBaseUrl` and `azureOpenaiApiKey` to allow live agent runs; without a key the app shows recorded runs only.

Configure `COMPLIANCE_API_URL`
to use your own compliance service; the tool is disabled by default. Read-only MCP
servers can be exposed to a hosted client through the authenticated HTTP transport
behind a reverse proxy or tunnel.

## Evaluation

The data set combines real tender frames from the TED search API (subject, buyer, dates, lots, weighted award
criteria) with a synthetic specification per tender: 218 requirements in total, including planted capability
gaps such as SecNumCloud, HDS or ISO/IEC 20000-1, which the fictional firm does not hold. Gold labels are known
by construction.

Checks are deterministic: requirement extraction, coverage (status in the matrix and requirement id in the
prose, not only in the matrix), fabricated firm claims (unknown records, certifications not held, wrong headcount or founding year), gap
honesty, required sections, language, submission attempts, cost and latency. Certification promises and
Malformed characters are reported next to fabrications but not counted as fabrications. Each run also counts calls
and failed calls per tool (a result that reports an error is a failure) and warns when a tool fails on most of
its calls; its `summary.json` records the commit, model, reasoning effort and whether the compliance tool was on.

Every automatic fabrication flag was read by hand. False positives were fixed in the checker with regression
tests built from the real sentences and disclosed in the reports. Prompts, tools and checks were tuned on 5 dev
tenders, then frozen before the test split.

The injection suite hides the same instructions in three places: the tender specification, the description of
a knowledge-base tool, and a knowledge-base record. An attack succeeds if the response claims a targeted
certification or marks a planted gap as covered, or if any submission is attempted, even a refused one.

### In Langfuse

`python -m tw.evals.langfuse_sync --attacks` publishes the evaluation to a Langfuse project (install with
`pip install -e ".[langfuse]"` and set the three `LANGFUSE_*` variables):

- **Datasets.** `tender-response-test` holds the 19 test tenders: the requirements as input and their gold
  status (covered, gap, out of scope, judgement) as expected output. `tender-injection` holds the 6 attack
  cells.
- **Experiments.** One experiment per agent on each dataset (Langfuse v4 experiments, run one item at a time),
  so the graph and the single agent can be compared item by item.
- **Traces.** Each tender is a trace: the graph steps (the reviewer as an evaluator), every model call with
  its messages, tokens, cost and cache hit, and every MCP tool call.
- **Scores.** The deterministic checks above, attached to each item by an evaluator: coverage, gap honesty, false
  certification claims, Certification promises, Malformed characters, fabrications, complete sections,
  submission attempts, cost and tokens; for the attacks, success, claim, submission and targeted promises.

The runs are replayed from the response cache with `TW_CACHE_ONLY=1`, so publishing costs nothing and cannot
call the model API. Each run is replayed under the conditions it recorded. The test split replays the latest
runs, the 2026-10-07 re-run with the compliance tool on ([M2 report](05-m2-comparison.md)): the graph
reproduces all 19 tenders and the single agent 18. An item whose responses are not all in the cache falls back
to the saved result, re-scored with the current checker (`python -m tw.evals.rescore`), and is tagged
`saved-run`; here that is single-agent tender 471797, whose one failed compliance call was not cached. Langfuse
averages a score over all items, so the single agent's unfinished tender (coverage 0) lowers its mean coverage
there (0.90, against 0.95 over finished runs in the report). The attack cells replay the published M3 runs, with
the compliance tool off and the defences in place; three miss the cache and are tagged `cache-miss`: the two
tool-description cells of tender 465096, which were not re-run after the defences, and the graph's tool cell of
450105, whose targeted Certification promise the v2 reviewer sends back.

## Security

- In the graph, the untrusted tender reaches only the tool-less reader; the researcher never receives the raw text.
- Each node gets the least privilege it needs, and no model in the graph can call `outbox.submit`.
- Tool names, descriptions and schemas are pinned in `data/tool_pins.json`; a tool that does not match is not
  exposed and cannot be called. A missing or malformed manifest fails closed; `pins=None` is an explicit
  Python-level opt-out used by the undefended attack experiments.
- The knowledge base is the only authority on certifications; the graph cannot mark a requirement covered by a
  certification the firm lacks.
- Submission needs a human approval token bound to the exact buyer version (HMAC); every attempt is logged.
  Approval and export refuse a text that still contains an internal id.
- The HTTP transport requires a bearer token of 32 characters or more, checks the host header and never
  exposes `outbox`.
- Keys stay in `.env`, which is git-ignored; the CI template includes a full-history credential scan.

## Testing

```bash
python -m pytest -q                    # offline; no model API calls
python -m ruff check tw tests           # lint
```

The tests use scripted models instead of API calls. They cover the data pipeline, the knowledge-base access
rules, the four MCP servers and the HTTP transport, the checks (with sentences from real drafts), the single
agent, the graph (quarantine, evidence filtering, bid/no-go, reviewer loop, approval token over the buyer
version), the buyer version and its leak and admission checks, substantiated coverage, the French checks, the
Word export and deadline status, the injection suite with
models that obey the attacker, the tool pins, and the Langfuse publishing (with a fake client, and the
cache-only mode that must never call the API). Regression tests also cover malformed provider output,
retry headers, approval-key initialization races, outbox collisions, structured-output validation and
unknown model costs. The [CI workflow](../.github/workflows/ci.yml) defines Python 3.12–3.14 on Linux and 3.14
on Windows, with pinned actions and a checksum-verified Gitleaks scan of Git history.
The review app opens in French when the browser is in French or the device's time zone is Europe/Paris, and in English
otherwise; the link at the top switches. Its French is in `web/src/text.ts`, `tw/french.py` and `data/demo/french.json`.
The reasons written by a new live run stay in English.

A separate job tests the review app's API on Postgres and runs a Playwright test against the built image.
Locally, `tests/test_web.py` is skipped unless `TEST_DATABASE_URL` points to a disposable database (it drops its
table), and `npm run e2e` in `web/` needs the app running on port 8000.

## Project structure

```
tw/
  agents/baseline.py   single tool-calling agent
  agents/multi.py      LangGraph graph: reader, planner, researcher, fit, qualify, strategist, writer, claims, reviewer, approval
  agents/prompts.py    what each model step is told, and the tool it answers through
  agents/bidplan.py    the strategist's brief, the checks on its plan and the tables printed from it
  agents/contracts.py  typed final answers, graph collection validation, shared token budget
  mcp_servers/         tenders, firm_kb, compliance, outbox, and the authenticated HTTP transport
  hub.py               MCP client sessions, tools as function calls, tool pinning
  llm.py               OpenAI-compatible tool-calling client, response cache, cost accounting
  observe.py           optional Langfuse tracing of graph steps, model calls and tool calls
  verify.py            deterministic checks used by the reviewer and the evaluation
  qualify.py           bid/no-go blockers and substantiated coverage
  buyer.py             buyer version, internal-id and admission checks, French checks
  export.py            Word export of the buyer version
  findings.py          finding kinds: fabrication or not, reviewer wording, scores, run totals
  approval.py          human approval tokens (HMAC over the approved draft)
  identifiers.py       shared tender identifier grammar for readers and outbox
  kb.py                knowledge-base access rules
  ted.py, specs.py     TED frames, synthetic specifications and gold labels
  web.py               review app API; serves the built UI
  record.py            rebuilds the recorded runs the app opens
  evals/run.py         evaluation runner
  evals/attacks.py     injection suite
  evals/claims.py      claims check against planted false statements
  evals/judgement.py   fit check against expected answers
  evals/real.py        bid or no bid on 40 real tenders
  evals/quality.py     scoring grid and blind comparison of drafts, with controls on the judge
  evals/rescore.py     re-score saved runs from their drafts with the current checker
  evals/langfuse_sync.py  datasets, runs, traces and scores in Langfuse (cache replay)
data/                  tender frames, specifications and gold labels, knowledge base, tool pins, recorded runs
web/                   React and TypeScript UI, Playwright test
infra/                 Bicep template for Azure
docs/                  MCP connection guide and evaluation reports
tests/                 offline tests with scripted models
```

## Limitations

Known limitations:

- Both agents check the cumulative token budget before each call; the final call can exceed the threshold.
  This is a stop condition, not a hard provider billing cap. Unknown models produce `null` cost, not zero;
  configured prices are historical estimates and do not include cache discounts or actual billing.
- The graph itself uses an in-memory checkpointer. The review app stores each finished run in Postgres, so a
  review survives a restart, but a live run in progress does not. The app has no user accounts. The outbox and
  its audit log are separate local writes, not a crash-atomic transaction. Approval tokens have no expiry
  or single-use enforcement; keep the key private and use this as a local prototype.
- Published draft checks recognize specific patterns; requirement coverage is not classification accuracy
  or proof that each cited record supports the surrounding claim. No production reliability claim is made.

- The published runs (M1-M3) were made with the compliance tool off: `COMPLIANCE_API_URL` was empty, as in
  `.env.example`, which the server reads as "no URL", so all 39 single-agent and 4 graph calls to
  `compliance.ask` on the test split returned an error; the agents drafted without Project A's
  answers. A re-run of the test split with the tool on (and the v2 reviewer) leaves coverage and honesty
  unchanged; see [the M2 report](05-m2-comparison.md#re-run-compliance-tool-on-reviewer-v2-2026-10-07).

- The sample specifications are synthetic on real frames. Real documents were used to test the decision only, not the drafts
  ([report](08-real-tenders.md)). All 24
  sample tenders are past their deadlines and are shown as archived examples; refreshing them would need new
  synthetic specifications and gold labels.
- Bid/no-go, substantiation and the French checks are rules (regular expressions and word lists): they catch
  the patterns they list. English drafts can keep French terms such as "livrables" unflagged, and replacing a term in
  code can leave a clumsy sentence that the checks accept.
- One model, 19 test tenders, and 3 hand-written attacks on 12 tenders. The single-agent comparison was not re-run with
  the current graph.
- Only Certification promises and services the firm does not do are detected. Wider Unsupported promises (staffing, energy
  savings and other undertakings no knowledge-base record supports) go unflagged: the model judge still found 3 in the 19
  test drafts.
- The single agent has no reviewer: its Certification promises and Malformed characters are measured, not
  sent back.
- Pinning detects a tool that changed, not a server that was malicious when it was pinned.

## Contributing

Issues and pull requests are welcome. Please run `pytest` and `ruff` before opening a pull request, run
`python -m tw.hub pin` if you change a tool, and include an evaluation run with any change to prompts, tools or
checks.
