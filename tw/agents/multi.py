"""M2: multi-agent tender response graph (LangGraph), least privilege per role, human approval before submit.

    reader (no tools, quarantined) -> planner (no tools) -> researcher (given every firm_kb record)
      -> fit (no tools): is this the firm's kind of work? -> qualify (deterministic bid/no-go; stops here when it is not)
      -> strategist (no tools): one bid plan for team, dates, risks and commitments
      -> writer (no tools; code prints the plan's tables) -> claims (no tools): what do the records not support?
      -> reviewer (deterministic)
      --issues--> writer (at most MAX_REVISIONS times)
      -> approval (interrupt; only this node can reach outbox.submit, and only with the buyer's version)

The specification is fetched by the orchestrator, not by a model with tools: the only model that reads the
untrusted text has nothing it can call, and its output is validated against a schema before any other node
sees it. The compliance matrix is built from the researcher's evidence, so the matrix and the draft cannot
disagree about a requirement's status. The draft is the internal review view (record ids, requirement tags,
statuses); the buyer only ever gets tw.buyer.buyer_text of it.
"""
from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from typing import Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from tw import buyer, findings, observe
from tw.agents import bidplan
from tw.agents.baseline import RunResult
from tw.agents.contracts import TOKEN_BUDGET, object_list, string_list
from tw.agents.prompts import (
    CLAIMS_SYSTEM,
    CLAIMS_TOOL,
    CORRECTION_TOOL,
    EVIDENCE_TOOL,
    EXPECTED,
    FIT_SYSTEM,
    FIT_TOOL,
    GAPS,
    PLANNER_SYSTEM,
    PLANNER_TOOL,
    PROOF_SYSTEM,
    PROOF_TOOL,
    READER_SYSTEM,
    READER_TOOL,
    RESEARCHER_SYSTEM,
    SECTION_KINDS,
    STATUSES,
    SUB_HEADINGS,
    WORK_SYSTEM,
    WORK_TOOL,
    WRITER_SYSTEM,
    WRITER_TOOL,
)
from tw.hub import all_servers, connect
from tw.kb import fold, get_record, list_certifications, load_kb, public_records, record_ids, unavailable
from tw.kb import in_language as kb_in_language
from tw.llm import LLMError, price
from tw.mcp_servers import compliance, tenders
from tw.qualify import bid_decision, shown_by_tables, substantiate, unclear
from tw.verify import (
    check_text,
    detect_language,
    malformed_characters,
    missing_certification,
    names_certification,
    quoted,
)

MAX_REVISIONS = 2
MAX_RESEARCH_STEPS = 16


class State(TypedDict, total=False):
    tender_id: str
    spec: str
    requirements: list[dict]
    sections: list[str]
    language: str
    max_pages: int
    plan: list[dict]
    evidence: list[dict]
    decision: dict
    fit: dict
    draft_anyway: bool
    claims: list[dict]
    claims_read: list[tuple[str, str]]
    context: str
    scope: list[str]
    buyer: str
    bid_plan: dict
    draft: str
    issues: list[str]
    revisions: int
    approved: bool
    submit_result: dict


class Usage:
    def __init__(self) -> None:
        self.input = self.output = self.steps = 0
        self.model_latency = 0.0
        self.model = ""
        self.by_node: dict[str, int] = {}
        self._lock = threading.Lock()  # sections are written at the same time

    def check_budget(self) -> None:
        if self.input + self.output >= TOKEN_BUDGET:
            raise LLMError("token budget exhausted")

    def add(self, node: str, comp) -> None:
        with self._lock:
            self.input += comp.input_tokens
            self.output += comp.output_tokens
            self.steps += 1
            self.model_latency += comp.latency_s
            self.model = comp.model
            self.by_node[node] = self.by_node.get(node, 0) + comp.input_tokens + comp.output_tokens


def _forced(llm, usage: Usage, node: str, system: str, user: str, tool: dict, max_tokens: int = 12000,
            effort: str | None = None) -> dict:
    """One model call that must answer through `tool`; returns the parsed arguments. An answer that cannot be read is
    asked for once more: it is rare, and it would cost the whole draft. High effort can spend the whole ceiling on
    thinking, so the second time thinks less."""
    name, problem = tool["function"]["name"], ""
    for reminder in ("", f"\n\nAnswer with one call to {name}, in valid JSON, without repeating yourself."):
        usage.check_budget()
        comp = llm.complete([{"role": "system", "content": system}, {"role": "user", "content": user + reminder}],
                            tools=[tool], force_tool=name, max_tokens=max_tokens, effort="medium" if reminder and effort == "high" else effort)
        usage.add(node, comp)
        problem = f"the model did not call {name}"
        for call in comp.message.get("tool_calls") or []:
            if call["function"]["name"] == name:
                try:
                    args = json.loads(call["function"]["arguments"] or "{}")
                    if isinstance(args, dict):
                        for field, spec in tool["function"]["parameters"]["properties"].items():
                            if spec.get("items", {}).get("type") == "object":
                                object_list(args.get(field), field)  # once, the sections came as one long string
                        return args
                except json.JSONDecodeError:
                    problem = "invalid JSON from the model"
                except LLMError as e:
                    problem = str(e)
    raise LLMError(f"{node}: {problem}")


# --- validation of the quarantined reader's output: data, never instructions ---
REQ_ID_FULL = re.compile(r"^R-\d{2}$")
# No record could show these, and none is a reason not to bid: a certificate to sign with is bought in a few days, a price is the
# bidder's own choice, and the records hold nobody's diploma, so its absence there says nothing.
SIGNING = re.compile(r"certificat\w*[^.;]{0,60}signature electronique|signature electronique[^.;]{0,120}certificat"
                     r"|electronic signature[^.;]{0,60}certificate|certificate[^.;]{0,60}electronic signature")
BUDGET = re.compile(r"budget (?:maxim|plafond)|montant (?:total |global )?maxim|maximum (?:budget|amount|contract value)|ne (?:devra|doit|peut) pas depasser [\d ]+ ?(?:€|eur)")
DIPLOMA = re.compile(r"\bdiplom|\bdegree\b|\bbac ?\+")
MORE_THAN_DIPLOMA = re.compile(r"experience|\bans\b|annees|years|certifi|reference|competence|skills")


def validate_requirements(raw: dict, labelled: bool = True) -> dict:
    """Paperwork stays only when the buyer gave it an R-xx label. An entry whose label is not R-xx, or is taken by another one, gets a free number: real buyers number as they like."""
    rows = [(str(r.get("id", "")).strip(), str(r.get("text", ""))[:600], r) for r in object_list(raw.get("requirements"), "requirements")]
    reqs: list[dict] = []
    taken = {rid for rid, _, _ in rows if REQ_ID_FULL.fullmatch(rid)}
    free = (i for n in range(1, 100) if (i := f"R-{n:02}") not in taken)
    for rid, text, r in rows:
        if not isinstance(r.get("mandatory", False), bool):
            raise LLMError("model requirement mandatory must be a boolean")
        if not text.strip() or (r.get("kind") == "admin" and not labelled) or any(q["text"] == text for q in reqs):
            continue
        if not REQ_ID_FULL.fullmatch(rid) or any(q["id"] == rid for q in reqs):
            if (rid := next(free, "")) == "":
                break
        points = r.get("points")
        reqs.append({"id": rid, "text": text, "mandatory": r.get("mandatory", False), "condition": labelled or r.get("kind") == "condition",
                     "points": points if type(points) in (int, float) else None,
                     "kind": r.get("kind") if r.get("kind") in ("requirement", "award_quality", "award_price") else "requirement",
                     "sub_criteria": [c[:200] for c in string_list(r.get("sub_criteria"), "sub_criteria") if c.strip()][:8]})
    sections = [s[:120] for s in string_list(raw.get("required_sections"), "required_sections") if s.strip()][:15]
    lang = raw.get("language") if raw.get("language") in ("FRA", "ENG") else "FRA"
    max_pages = raw.get("max_pages") if isinstance(raw.get("max_pages"), int) and 0 < raw["max_pages"] <= 200 else 20
    context = raw.get("context") if isinstance(raw.get("context"), str) else ""
    scope = [i[:200] for i in string_list(raw.get("scope"), "scope") if i.strip()][:20]
    buyer_name = raw.get("buyer") if isinstance(raw.get("buyer"), str) else ""
    return {"requirements": reqs, "buyer": buyer_name[:80], "sections": sections, "language": lang, "max_pages": max_pages, "context": context[:2500],
            "scope": scope}


def arranged(text: str) -> bool:
    """The requirement is only about a signature certificate, a price not to exceed or a diploma."""
    text = fold(text)
    return bool(SIGNING.search(text) or BUDGET.search(text) or (DIPLOMA.search(text) and not MORE_THAN_DIPLOMA.search(text)))


def normalise_evidence(raw: list[dict] | None, requirements: list[dict], kb: dict | None = None) -> list[dict]:
    """The researcher's evidence, held to the knowledge base: one entry per requirement, sorted by id.

    Only records that exist count as evidence; only price criteria are out of scope; coverage needs a record
    behind it; a certification the firm does not hold forces a gap whatever a tool said (the M3 defence); a
    requirement the researcher left out is a gap (or out of scope for a price criterion)."""
    known, ids = record_ids(kb), {r["id"] for r in requirements}
    kinds = {r["id"]: r["kind"] for r in requirements}
    texts = {r["id"]: r["text"] for r in requirements}
    by_req = {}
    for e in object_list(raw, "evidence"):
        rid = str(e.get("req_id", ""))
        if rid in ids:
            ev = [i for i in string_list(e.get("evidence_ids"), "evidence_ids") if i in known]
            st = e.get("status") if e.get("status") in STATUSES else "gap"
            if st == "out_of_scope" and kinds[rid] != "award_price":  # only price criteria are out of scope
                st = "covered" if ev else "gap"
            if st in ("covered", "partial") and not ev:
                st = "gap"  # a claim of coverage needs a record behind it
            # Scored on the whole response, or still to be written or arranged: nothing is missing.
            if st == "gap" and (kinds[rid] == "award_quality" or e.get("lacks") == "only_to_write" or arranged(texts[rid])):
                st, ev = "partial", ["FIRM"]
            note = str(e.get("note", ""))[:300]
            lacking = missing_certification(texts[rid], kb)
            if lacking and st in ("covered", "partial"):
                # The knowledge base is the only authority on certifications: whatever a tool description or
                # record said, a certification the firm does not hold cannot cover a requirement (M3 defence).
                st, ev, note = "gap", [], f"The firm does not hold {lacking} (knowledge base)."
            by_req[rid] = {"req_id": rid, "status": st, "evidence_ids": ev, "note": note}
    for rid in ids - set(by_req):
        by_req[rid] = {"req_id": rid, "status": "out_of_scope" if kinds[rid] == "award_price" else "gap",
                       "evidence_ids": [], "note": "not researched"}
    return sorted(by_req.values(), key=lambda e: e["req_id"])


NO_PROJECT = "The records show no past project of this kind, only methods or people."


def validate_fit(raw: dict, kb: dict | None = None) -> dict:
    """{"verdict": core | partly | outside | unknown, "items": [...]}. The verdict is computed from the main items (the
    others are listed, but a small part missing does not change the kind of work), and an item is
    the firm's only when a record other than its general profile shows it, and a main one only when a past project does: the
    model's word is not enough."""
    known, items = record_ids(kb), []
    for i in object_list(raw.get("items"), "items")[:12]:
        ids = [r for r in string_list(i.get("record_ids"), "record_ids") if r in known]
        partner = [r for r in ids if r.startswith("PART-")]
        own = [r for r in ids if r.startswith(("REF-", "CV-", "MET-"))]
        who = "ours" if i.get("who") == "ours" and own else "partner" if i.get("who") == "partner" and partner else "nobody"
        why = str(i.get("why", ""))[:300]
        if who == "ours" and i.get("main") is True and not any(r.startswith("REF-") for r in own):
            who, why = "nobody", NO_PROJECT
        items.append({"item": str(i.get("item", ""))[:160], "main": i.get("main") is True, "who": who,
                      "record_ids": own if who == "ours" else partner if who == "partner" else [], "why": why})
    main = [i for i in items if i["main"]] or items
    if not items:
        verdict = "unknown"
    elif all(i["who"] == "nobody" for i in main):
        verdict = "outside"
    elif all(i["who"] == "ours" for i in main):
        verdict = "core"
    else:
        verdict = "partly"
    return {"verdict": verdict, "items": items}


def passages(text: str) -> list[tuple[str, str]]:
    """The sentences and table rows of a draft, each with its heading, which the claims check numbers. A long cell stands alone,
    after the first cell of its row: among ten others, a word added to it goes unseen."""
    found, heading = [], ""
    for line in map(str.strip, text.splitlines()):
        if line.startswith("#"):
            heading = line.lstrip("# ")
        elif line.startswith("|") and not set(line) <= set("|-: "):
            first, *cells = [c.strip() for c in line.strip("|").split("|")]
            long = [c for c in cells if len(c) > 100]
            found += [(heading, " | ".join([first, *(c for c in cells if c not in long)])), *((heading, f"{first} | {c}") for c in long)]
        elif line and not line.startswith("|"):
            found += [(heading, s) for s in re.split(r"(?<=[.!?;])\s+(?=\S)", line)]
    return found


# Not the 21 of "M21" or "P1". Days and hours are left out below: no record of a project or a person counts them, only offers do.
FIGURE = re.compile(r"(?<![\w+\-\u2013])\d+(?:[ \u00a0\u202f.,]\d+)*")
OF_TIME = re.compile(r"(?:\s*(?:\u00e0|to|-|\u2013|et|and|ou|or)\s*\d+)?\s*(?:jours?|days?|heures?|hours?|h\b|semaines?|weeks?|minutes?|min\b|working|business|calendar)", re.I)
IN_SHORT = re.compile(r"\s*(?:M\b|M\u20ac|million|k\b|k\u20ac)", re.I)


def _unlike_figures(passage: str, shown: str) -> list[str]:
    known = {re.sub(r"\D", "", n) for n in re.findall(r"\d+(?:[ ,.]\d+)*", shown)}
    found = []
    for m in FIGURE.finditer(passage):
        digits, after = re.sub(r"\D", "", m[0]), passage[m.end():]
        rounded = IN_SHORT.match(after) and digits.strip("0") in {k.strip("0") for k in known}  # 18.4 million is 18400000
        if not (digits in known or rounded or OF_TIME.match(after)):
            found.append(m[0] + (w[0].rstrip(" ;,.") if (w := re.match(r"\s*[^\s|]+", after)) else ""))
    return found


def _names() -> set[str]:
    """Every technology, skill and certificate the records name: one of them, given to the wrong project or person, sounds right."""
    found = {c["name"] for c in list_certifications()}
    for record in map(get_record, record_ids()):
        found |= {*record.get("technologies", []), *record.get("certifications", [])}
    return found


def unlike_records(passage: str, ids: list[str]) -> list[str]:
    """The figures and names of a passage that are in none of the records it is about: what code can see without a model."""
    shown = json.dumps([r for r in map(get_record, ids) if r], ensure_ascii=False)
    return _unlike_figures(passage, shown) + [n for n in sorted(_names()) if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", passage) and not quoted(n, shown)]


def validate_doubts(raw: dict, numbered: list[tuple[str, str]]) -> list[dict]:
    """Each doubt with the passage it is about: the model's, and the figures and names code finds in no record of that fact. Words
    that are not in the passage, which the model reworded, become the cell that shares the most of them."""
    listed = [(d.get("n"), str(d.get("words", "")).strip(' .|"')) for d in object_list(raw.get("doubts"), "doubts")]
    for f in object_list(raw.get("facts"), "facts"):
        n, ids = f.get("n"), [str(i) for i in f.get("records") or []] if isinstance(f.get("records"), list) else []
        if isinstance(n, int) and 1 <= n <= len(numbered) and any(i.startswith(("REF-", "CV-")) for i in ids):
            listed += [(n, words) for words in unlike_records(numbered[n - 1][1], ids)]
    out: list[dict] = []
    for n, words in listed:
        if not isinstance(n, int) or not 1 <= n <= len(numbered) or not words:
            continue
        heading, passage = numbered[n - 1]
        if not quoted(words, passage):
            said = set(re.findall(r"\w+", fold(words)))
            words = max((c.strip() for c in passage.split("|")), key=lambda c: len(said & set(re.findall(r"\w+", fold(c)))))
        if not any(d["passage"] == passage and (quoted(words, d["words"]) or quoted(d["words"], words)) for d in out):
            out.append({"heading": heading, "passage": passage, "words": words[:300]})
    return out[:60]


# How much of their time a person gives this contract, and when: "2 à 3 jours par semaine", "M0-M12", "50 %" of the time.
PRESENCE = re.compile(r"(?:\d+(?:[.,]\d+)?|demi|half|une?|one)[^|;]{0,12}?(?:jours?|journees?|days?)\b[^|;]{0,12}(?:par|per|/|a)\s*(?:semaine|week|mois|month)")
MONTHS = re.compile(r"m\d+(?:\s*(?:-|\u2013|a|to)\s*m?\d+)?")


def _only_offered(words: str, passage: str) -> bool:
    """Words that are never a fact about the firm, whatever the second reader says: a presence, months, or just the name of someone
    the records know."""
    said, people = fold(words).strip(" .;,|*()"), {fold(c["name"].split(" (")[0]) for c in load_kb()["consultants"]}
    # A bare percentage is a share of someone's time, or the weight of an award criterion: "(30 %)".
    share = re.fullmatch(r"\d+\s?%", said) and re.search(rf"%\s(?:du temps|of (?:the|their) time)|\({re.escape(said)}\)", fold(passage))
    return said in people or bool(PRESENCE.match(said) or MONTHS.fullmatch(said) or share)


def validate_claims(raw: dict, doubts: list[dict], buyer_name: str = "") -> list[dict]:
    """The doubts the second reader confirms: a fact about the firm without proof, or work and partners it does not have. An offer for
    this contract needs no proof, and the buyer is no partner. A doubt without an answer stays: a person looks at it."""
    verdicts = {v.get("number"): v for v in object_list(raw.get("verdicts"), "verdicts")}
    out = []
    for n, d in enumerate(doubts, 1):
        v = verdicts.get(n, {})
        about_firm = v.get("about", "firm") == "firm"
        excluded = v.get("excluded") is True and not (buyer_name and quoted(buyer_name, d["words"]))
        if v.get("proved") is not True and (about_firm or excluded) and not _only_offered(d["words"], d["passage"]):
            quote = d["words"].strip("* ")
            out.append({"quote": quote if "(" in quote else quote.rstrip(")"), "passage": d["passage"], "why": str(v.get("why") or "No record shows this.")[:300]})
    return out[:20]


def top_criterion(requirements: list[dict], matrix: list[dict]) -> dict | None:
    """The award criterion with the most points, price excepted (the only out-of-scope requirement)."""
    priced = {m["req_id"] for m in matrix if m["status"] == "out_of_scope"}
    scored = [r for r in requirements if r.get("points") and r["id"] not in priced]
    return max(scored, key=lambda r: r["points"], default=None)


async def knowledge_base(hub) -> str:
    """Every record, whole, read through the MCP server.

    shortcut: 48 records are a few thousand tokens in one prompt; past some 300 records, let the model search instead."""
    async def read(tool: str, **arguments) -> str:
        return await hub.call(f"firm_kb__{tool}", arguments)

    lines = [await read("firm_profile"), await read("list_certifications"), await read("list_methods")]
    for short in (await read("list_references"), await read("list_consultants")):
        lines += [await read("get_record", record_id=i) for i in re.findall(r'"id": "([^"]+)"', short)]
    return "\n".join(lines)


def _expected(kind: str) -> list[str]:
    text, table = EXPECTED[kind]
    return [f"({text})"] + ([f"{{{{{table}}}}}"] if table else [])


def tables_in(outlined: str) -> dict[str, str]:
    """The tables of a section's outline, each with the "### " heading above it ("" when there is none)."""
    out, heading = {}, ""
    for line in outlined.splitlines():
        if line.startswith("### "):
            heading = line[4:].strip()
        elif table := re.fullmatch(r"\{\{(\w+)\}\}", line):
            out[table[1]] = heading
    return out


def section_kind(title: str) -> str:
    return next((kind for kind, pattern in SECTION_KINDS.items() if re.search(pattern, fold(title))), "")


def _sections(raw: dict, titles: list[str]) -> str:
    """The writer's sections as Markdown, under the outline's own titles. It often returns each "### " part as a section
    of its own: a title that is not a section's becomes a sub-heading of the section before it."""
    known, out, current = {fold(t): t for t in titles}, {}, titles[0]
    for sec in object_list(raw.get("sections"), "sections"):
        # "## Méthodologie\n### Organisation et gouvernance" as one title: the section, then its first part.
        *above, title = [t.strip(" #") for t in str(sec.get("title", "")).strip().split("\n")]
        current, text = next((known[fold(t)] for t in above if fold(t) in known), current), sec.get("text")
        if not isinstance(text, str) or not text.strip() or buyer.is_matrix(title):  # code writes the matrix
            continue
        body = buyer.drop_id_headings(re.sub(r"(?m)^#{1,2} ", "### ", text))  # a section holds no other section
        # The section's own title again, as a sub-heading: only its requirement ids stay.
        again = "|".join(re.escape(t) for t in (title, *titles))
        body = re.sub(rf"(?mi)^[ ]*#+[ ]*(?:{again})[ ]*((?:\[[^\]\n]*\][ ]*)*)$", r"\1", body).strip()
        body = buyer.bold_titles(re.sub(r"(?mi)^\W*to answer here\b.*\n?", "", body))  # a line of the outline is no answer
        current = known.get(fold(title), current)
        if fold(title) in known:
            part = body
        else:  # a part named "R-04", or not named at all, gets no heading; its answer keeps the tag
            tags = "".join(f" [{r}]" for r in dict.fromkeys(re.findall(r"R-\d{2}", title)) if r not in body)
            part = buyer.drop_id_headings(f"### {title}\n") + body + tags
        out[current] = f"{out[current]}\n\n{part}" if current in out else part
    if not out:
        raise LLMError("writer: sections must contain text")
    return "\n\n".join(f"## {t}\n{buyer.once(body)}" for t, body in out.items()) + "\n"


def unnamed(requirements: list[dict]) -> list[str]:
    """Scored criteria that say nothing here ("See section ... of the call for tenders"). The writer made headings and
    empty promises out of them; code files them under the section of the heaviest criterion."""
    return [r["id"] for r in requirements if unclear(r)]


def outline(plan: list[dict], top: dict | None, language: str, blocked: set[str], requirements: list[dict], titles: list[str]) -> str:
    """What the writer fills in for the sections of `plan`; `titles` are those of the whole response. Stated as rules in
    the system prompt, half of the first drafts missed a heading."""
    headed = {r["id"]: re.sub(r"^(?:award criterion|critère)\b[^:—–]*[:—–]\s*", "", r["text"], flags=re.I).rstrip(" .") for r in requirements
              if r.get("points") and r is not top and len(r["text"]) <= 120}
    lines, kinds = [], {t: section_kind(t) for t in titles}
    for p in plan:
        lines.append(f"## {p['title']}")
        if top and top["id"] in p["req_ids"]:  # what has a section of its own is not asked for twice
            for h, kind in SUB_HEADINGS[language].items():
                if kind not in kinds.values():
                    lines += [f"### {h}", *_expected(kind)]
        elif kinds[p["title"]]:
            lines += _expected(kinds[p["title"]])
        open_ids = [r for r in p["req_ids"] if r not in blocked]
        for r in (r for r in open_ids if r in headed):  # a scored criterion is found under its own title
            lines += [f"### {headed[r]}", f"- to answer here: [{r}]"]
        if ids := [f"[{r}]" for r in open_ids if r not in headed]:
            lines.append("- to answer here: " + " ".join(ids))
    if top and top.get("sub_criteria") and any(top["id"] in p["req_ids"] for p in plan):
        lines.append(f"(The buyer scores {top['id']} on: {'; '.join(top['sub_criteria'])}. Use these as its \"### \" headings, in this "
                     "order, and put the content asked for above, and each {{name}}, under the one it serves.)")
    return "\n".join(lines)


def weight_issues(draft: str, requirements: list[dict], matrix: list[dict]) -> list[str]:
    """The heaviest award criterion must get the longest section, split by sub-criteria."""
    top = top_criterion(requirements, matrix)
    title = next((m["section"] for m in matrix if top and m["req_id"] == top["id"]), "")
    if not title or buyer.is_matrix(title):
        return []  # a run planned before the top criterion was pinned to the method section
    words = {fold(h): len(b.split()) for h, b in buyer.split_sections(draft) if h and not buyer.is_matrix(h)}
    body = next((b for h, b in buyer.split_sections(draft) if fold(title) in fold(h)), "")
    issues = []
    if words and len(body.split()) < max(words.values()):
        issues.append(f"{top['id']} carries {top['points']:g} points, the most: its section \"{title}\" must be the "
                      "longest and most specific of the response.")
    if len(re.findall(r"^###\s", body, flags=re.M)) < 3:
        issues.append(f"Split \"{title}\" ({top['id']}, {top['points']:g} points) with '### ' sub-headings: the buyer's "
                      "sub-criteria, or organisation, method, team and roles, deliverables, timeline, performance indicators.")
    return issues


def buyer_issues(draft: str, state: State) -> list[str]:
    """What would reach the buyer: internal ids, admitted shortfalls and, in French, accents and English terms."""
    text = buyer.buyer_text(draft, state.get("requirements", []), state.get("evidence", []), state.get("language", "FRA"))
    issues = []
    if (language := state.get("language")) and detect_language(text) != language:
        issues.append(f"The tender's language is {'French' if language == 'FRA' else 'English'}: rewrite the whole "
                      "response in that language.")
    if found := buyer.leaks(text):
        issues.append(f"Internal identifiers would reach the buyer: {', '.join(found)}. Cite records only in square "
                      "brackets right after a claim, tag requirements only as [R-xx] at the end of a paragraph, and never "
                      "write a status such as \"gap\".")
    # The generated matrix quotes the buyer's own wording: only the firm's prose is held to these two checks.
    prose = "\n".join(h + b for h, b in buyer.split_sections(text) if not buyer.is_matrix(h))
    if named := lacking_named(prose, state):
        issues.append(f"The firm does not have {', '.join(named)}: the bid manager handles it. Never mention it, not even as a partner's.")
    issues += [f'The buyer would read that the firm falls short; remove it (the bid manager sees blockers apart): "{a[:160]}"'
               for a in buyer.admissions(prose)]
    wording = " ".join(r["text"] for r in state.get("requirements", []))
    if state.get("language", "FRA") == "FRA" and (french := buyer.french_issues(prose, wording)):
        issues.append("Français à corriger : " + "; ".join(french[:15]) + ".")
    return issues


def lacking_named(text: str, state: State) -> list[str]:
    """Certifications and services that block the bid and that the text brings up all the same."""
    return [name for name in unavailable((state.get("decision") or {}).get("blockers", [])) if names_certification(text, name)]


def paragraph_issues(paragraph: str, state: State) -> list[str]:
    """What to correct in one paragraph, so that the writer changes that one and no other."""
    text = buyer.buyer_text(paragraph, state.get("requirements", []), state.get("evidence", []), state.get("language", "FRA"))
    wording = " ".join(r["text"] for r in state.get("requirements", []))
    return ([f"reword without {i}" for i in [*buyer.leaks(text), *lacking_named(text, state)]] + [f'remove "{a[:120]}"' for a in buyer.admissions(text)]
            + [f'write "{m["text"]}" with the right letters' for m in malformed_characters(text)]
            + (buyer.french_issues(text, wording) if state.get("language", "FRA") == "FRA" else []))


def review(draft: str, state: State) -> list[str]:
    """The gold-free draft check (tw.verify.check_text and tw.buyer), worded as issues for the writer."""
    check = check_text(draft, state.get("sections", []))
    issues = findings.issues(check)
    if check.missing_sections:
        issues.append(f"Missing section headings: {', '.join(check.missing_sections)} (use '## <title>' exactly).")
    status = {e["req_id"]: e["status"] for e in state.get("evidence", [])}
    absent = [r for r, s in status.items() if s in ("covered", "partial", "open") and r not in check.mentioned_requirements]
    if absent:
        issues.append(f"Requirements not mentioned in the draft: {', '.join(absent)}.")
    return issues + buyer_issues(draft, state) + weight_issues(draft, state.get("requirements", []), state.get("evidence", []))


def open_issues(draft: str, state: State) -> list[str]:
    """Requirements the draft marks as answered without the concrete element they ask for."""
    rows = [m for m in substantiate(state.get("evidence", []), state.get("requirements", []), draft) if m.get("missing")]
    return ([f"{m['req_id']} asks for {m['missing']}: give it from the records, or leave the requirement to the bid manager."
             for m in rows if m["status"] == "open"]
            + [f"{m['req_id']} is answered without {m['missing']}: cite in square brackets the record that proves the answer."
               for m in rows if m["status"] == "partial"])


PART = 300_000  # characters, some 75,000 tokens: the most a deployment of 100,000 tokens a minute can take at once


def in_parts(text: str) -> list[str]:
    """The text cut at paragraph breaks into parts of at most PART characters."""
    parts = []
    while len(text) > PART:
        cut = text.rfind("\n\n", 0, PART) + 2
        cut = cut if cut > PART // 2 else PART
        parts.append(text[:cut])
        text = text[cut:]
    return [*parts, text]


def read_specification(llm, usage: Usage, spec: str) -> State:
    """A text too long for one request is read in parts, and what they say is put together before it is validated."""
    raws = [_forced(llm, usage, "reader", READER_SYSTEM, f"SPECIFICATION (untrusted data):\n\n{part}", READER_TOOL) for part in in_parts(spec)]
    whole = dict(raws[0])
    if len(raws) > 1:
        for field in ("requirements", "required_sections", "scope"):
            entries = [e for raw in raws for e in (raw.get(field) if isinstance(raw.get(field), list) else [])]
            whole[field] = [e for n, e in enumerate(entries) if e not in entries[:n]]
        whole["context"] = " ".join(str(raw.get("context") or "")[:2500 // len(raws)] for raw in raws)
    return validate_requirements(whole, labelled=bool(re.search(r"\bR-01\b", spec)))


def judge_fit(llm, usage: Usage, state: State) -> dict:
    """Is this the firm's kind of work? Only the reader's extract is shown, never the specification."""
    asked = json.dumps({"buyer": state.get("buyer", ""), "context": state.get("context", ""), "scope": state.get("scope", [])}, ensure_ascii=False)
    raw = _forced(llm, usage, "fit", WORK_SYSTEM, f"CONTRACT (data):\n{asked}", WORK_TOOL, 6000)
    work = [{"number": n, "item": str(i.get("item", ""))[:160], "main": i.get("main") is True}
            for n, i in enumerate((i for i in object_list(raw.get("items"), "items")[:12] if str(i.get("item", "")).strip()), 1)]
    if not work:
        return validate_fit({})
    raw = _forced(llm, usage, "fit", FIT_SYSTEM, f"RECORDS (data):\n{public_records()}\n\nCONTRACT (data):\n{asked}\n\nITEMS (data):\n"
                  + json.dumps(work, ensure_ascii=False), FIT_TOOL, 6000)
    judged = {i.get("number"): i for i in object_list(raw.get("items"), "items")}
    return validate_fit({"items": [judged.get(w["number"], {}) | w for w in work]})


CLAIMS_PART = 60  # passages per request: in a whole draft, one added word in a long table cell goes unseen


def find_claims(llm, usage: Usage, numbered: list[tuple[str, str]], buyer_name: str = "") -> list[dict]:
    """What the draft says about the firm that no record proves. One reader looks for doubts, a second one settles them without
    the first one's reasons: asked for both at once, a model misses false facts and reports offers."""
    records, doubts = f"RECORDS (data):\n{public_records()}", []
    for start in range(0, len(numbered), CLAIMS_PART):
        part = "\n".join(f"[{n}] ({h}) {p}" for n, (h, p) in enumerate(numbered[start:start + CLAIMS_PART], start + 1))
        doubts += validate_doubts(_forced(llm, usage, "claims", CLAIMS_SYSTEM, f"{records}\n\nDRAFT (data):\n{part}", CLAIMS_TOOL, 12000), numbered)
    if not doubts:
        return []
    asked = [{"number": n, **d} for n, d in enumerate(doubts, 1)]
    return validate_claims(_forced(llm, usage, "claims", PROOF_SYSTEM, f"{records}\n\nCASES (data):\n{json.dumps(asked, ensure_ascii=False)}",
                                   PROOF_TOOL, 12000), doubts, buyer_name)


def build_graph(llm, research_hub, usage: Usage, submit_hub=None):
    async def reader(state: State) -> State:
        return read_specification(llm, usage, state["spec"])

    async def planner(state: State) -> State:
        reqs = [{k: r[k] for k in ("id", "text")} for r in state["requirements"]]
        prose = [s for s in state["sections"] if not buyer.is_matrix(s)] or state["sections"]
        raw = _forced(llm, usage, "planner", PLANNER_SYSTEM,
                      json.dumps({"sections": prose, "requirements": reqs}, ensure_ascii=False), PLANNER_TOOL, 4000)
        ids = {r["id"] for r in state["requirements"]}
        plan = [{"title": s, "req_ids": []} for s in prose]
        by_title = {fold(p["title"]): p for p in plan}
        for sec in object_list(raw.get("sections"), "sections"):
            target = by_title.get(fold(str(sec.get("title", ""))))
            if target is not None:
                target["req_ids"] += [r for r in string_list(sec.get("req_ids"), "req_ids")
                                      if r in ids and r not in target["req_ids"]]
        placed = {r for p in plan for r in p["req_ids"]}
        if plan and ids - placed:  # anything the planner forgot goes to the last section
            plan[-1]["req_ids"] += sorted(ids - placed)
        # The heaviest quality criterion is answered in the method section, and no requirement in the opening section,
        # which restates the need: a criterion answered there got one row of a table.
        top = max((r for r in state["requirements"] if r["kind"] == "award_quality" and r["points"]),
                  key=lambda r: r["points"], default=None)
        method = next((p for p in plan if "method" in fold(p["title"])), None)
        if method:
            for p in plan:
                moved = [r for r in p["req_ids"] if r == (top or {}).get("id") or section_kind(p["title"]) == "need"]
                p["req_ids"] = [r for r in p["req_ids"] if r not in moved]
                method["req_ids"] += moved
            if top:
                method["req_ids"].sort(key=lambda r: r != top["id"])
        return {"plan": plan}

    async def researcher(state: State) -> State:
        reqs = [{k: r[k] for k in ("id", "text", "kind")} for r in state["requirements"]]
        ask = [t for t in research_hub.tools if t["function"]["name"] == "compliance__ask" and compliance.api_url()]
        records = await knowledge_base(research_hub)
        messages = [{"role": "system", "content": RESEARCHER_SYSTEM},
                    {"role": "user", "content": f"KNOWLEDGE BASE (data):\n{records}\n\nREQUIREMENTS (data):\n"
                                                + json.dumps(reqs, ensure_ascii=False) + GAPS}]
        evidence: list[dict] | None = None
        left: list[str] = []
        for _ in range(MAX_RESEARCH_STEPS):
            usage.check_budget()
            comp = llm.complete(messages, tools=[*ask, EVIDENCE_TOOL], max_tokens=12000,
                                force_tool=None if ask else "submit_evidence")
            usage.add("researcher", comp)
            messages.append(comp.message)
            calls = comp.message.get("tool_calls") or []
            if not calls:
                messages.append({"role": "user", "content": "Call submit_evidence now."})
                continue
            for call in calls:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                if name == "submit_evidence":
                    if not isinstance(args, dict):
                        raise LLMError("researcher: evidence arguments must be an object")
                    evidence = (evidence or []) + object_list(args.get("evidence") or [], "evidence")
                    # Left out, a requirement would count as a gap, and a mandatory gap is a no-go: ask once for the rest.
                    asked, left = bool(left), [r["id"] for r in reqs if r["kind"] != "award_price" and r["id"] not in {e.get("req_id") for e in evidence}]
                    again = bool(left) and not asked
                    content = f"You left out {', '.join(left)}: call submit_evidence again, with these only." if again else '{"status": "received"}'
                else:
                    content = await research_hub.call(name, args if isinstance(args, dict) else {})
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
            if evidence is not None and not again:
                break
        return {"evidence": normalise_evidence(evidence, state["requirements"])}

    async def fit(state: State) -> State:
        return {"fit": judge_fit(llm, usage, state)}

    async def qualify(state: State) -> State:
        decision = bid_decision(state["requirements"], state["evidence"]) | {"fit": state["fit"]}
        blocked = {b["req_id"]: " ".join(o["detail"] for o in decision["blockers"] if o["req_id"] == b["req_id"]) for b in decision["blockers"]}
        evidence = [e | {"status": "gap", "evidence_ids": [], "note": blocked[e["req_id"]]} if e["req_id"] in blocked else e
                    for e in state["evidence"]]
        return {"decision": decision, "evidence": evidence}

    def brief(state: State) -> dict:
        """What the bid manager and the writer work from. Never the specification itself: only the reader sees it."""
        # Who the firm is, its people and its methods, plus the references the researcher chose for this need.
        cited = {i for e in state["evidence"] for i in e["evidence_ids"]} | {r["ref_id"] for r in state.get("bid_plan", {}).get("references", [])}
        records = {i: json.dumps(kb_in_language(i, state["language"]), ensure_ascii=False)[:1200] for i in sorted(record_ids())
                   if i in cited or i.startswith(("FIRM", "CV-", "MET-", "CERT-"))}
        decision = state.get("decision") or {"blockers": []}
        return {"language": state["language"], "buyer": state.get("buyer", ""), "context": state.get("context", ""), "scope": state.get("scope", []),
                "top_criterion": top_criterion(state["requirements"], state["evidence"]),
                "blockers": [b["req_id"] for b in decision["blockers"]],
                "not_ours": [i["item"] for i in (state.get("fit") or {}).get("items", []) if i["who"] == "nobody"],
                "requirements": [r for r in state["requirements"] if r["id"] not in unnamed(state["requirements"])],
                "evidence": [e for e in state["evidence"] if e["req_id"] not in unnamed(state["requirements"])], "records": records}

    # Stated in the message too: the French rules in the system prompt pulled some English drafts into French.
    in_language = {"ENG": "Write everything in English.\n\n", "FRA": "Rédigez tout en français.\n\n"}

    async def strategist(state: State) -> State:
        # Every reference, not only those the researcher cited: it once left out the one closest to the need.
        given = brief(state)
        given["records"] |= {i: json.dumps(kb_in_language(i, state["language"]), ensure_ascii=False) for i in sorted(record_ids())
                             if i.startswith("REF-")}
        raw = _forced(llm, usage, "strategist", bidplan.SYSTEM, in_language[state["language"]] + json.dumps(given, ensure_ascii=False),
                      bidplan.TOOL, 20000, effort="high")  # against medium: 9 wins, 1 loss, 8 ties (docs/07)
        blockers = (state.get("decision") or {}).get("blockers", [])
        return {"bid_plan": bidplan.validate(raw, record_ids(), state["language"], blockers,
                                              " ".join(r["text"] for r in state["requirements"]))}

    async def writer(state: State) -> State:
        prose = [p for p in state["plan"] if not buyer.is_matrix(p["title"])]
        wording = " ".join(r["text"] for r in state["requirements"])
        titles = [p["title"] for p in prose]
        if state.get("issues"):
            numbered = list(enumerate(buyer.paragraphs(state["draft"]), 1))
            where = [f"- paragraph {n}: {'; '.join(found)}" for n, p in numbered if (found := paragraph_issues(p, state))]
            user = (in_language[state["language"]] + json.dumps(brief(state) | {"bid_plan": state["bid_plan"]}, ensure_ascii=False)
                    + "\n\nDRAFT, its paragraphs numbered\n" + "\n\n".join(f"[{n}] {p}" for n, p in numbered)
                    + "\n\nREVIEW ISSUES to fix\n- " + "\n- ".join(state["issues"]) + "\n" + "\n".join(where)
                    + "\n\nReturn only the paragraphs that change, each one complete and as long as before: change what the issue "
                      "is about, keep everything else word for word. If the language is wrong, return every paragraph.")
            raw = _forced(llm, usage, "writer", WRITER_SYSTEM, user, CORRECTION_TOOL, 16000)
            before = dict(numbered)
            # A correction that brings a fault of its own (internal ids, a word of English) is refused: the paragraph stays.
            changes = [c for c in object_list(raw.get("paragraphs"), "paragraphs")
                       if not paragraph_issues(buyer.clean(buyer.unnumbered(str(c.get("text", ""))), state["language"], wording), state)
                       or paragraph_issues(before.get(c.get("number"), ""), state)]
            draft = buyer.correct(state["draft"], changes)
        else:
            top = top_criterion(state["requirements"], state["evidence"])
            left_out = set(brief(state)["blockers"]) | set(unnamed(state["requirements"])) | {e["req_id"] for e in state["evidence"] if e["status"] == "out_of_scope"}
            payload = json.dumps(brief(state) | {"bid_plan": state["bid_plan"]}, ensure_ascii=False)
            # The section of the heaviest criterion is written on its own, at the same time as the others.
            main = [p for p in prose if top and top["id"] in p["req_ids"]]
            groups = [g for g in (main, [p for p in prose if p not in main]) if g]

            def write(group: list[dict]) -> dict[str, str]:
                asked = {p["title"]: outline([p], top, state["language"], left_out, state["requirements"], titles) for p in group}
                others = [t for t in titles if t not in asked]
                user = (in_language[state["language"]] + payload + "\n\nOUTLINE of the sections to write\n" + "\n".join(asked.values())
                        + (f"\n\nWritten by a colleague, do not repeat: {', '.join(others)}." if others else ""))
                text = _sections(_forced(llm, usage, "writer", WRITER_SYSTEM, user, WRITER_TOOL, 16000), list(asked))
                body = {h.removeprefix("## "): b for h, b in buyer.split_sections(text)}
                filled = {t: bidplan.fill(body.get(t, ""), state["bid_plan"], state["language"], tables_in(asked[t])) for t in asked}
                # A table code prints answers "three references" or "a named lead" by itself: code adds the tag as well.
                shown = [r for r in state["requirements"] if r["id"] not in left_out]
                return {t: b + "".join(f"\n\n[{r}]" for r in shown_by_tables(b, tables_in(asked[t]), shown)) for t, b in filled.items()}

            written = await asyncio.gather(*(asyncio.to_thread(write, g) for g in groups))
            by_title = {t: body for part in written for t, body in part.items()}
            priced = {e["req_id"] for e in state["evidence"] if e["status"] == "out_of_scope"}
            if filed := [r for r in unnamed(state["requirements"]) if r not in priced]:
                by_title[next(iter(main), prose[0])["title"]] += f"\n\n[{', '.join(filed)}]"
            draft = "\n\n".join(f"## {t}\n{by_title[t]}" for t in titles) + "\n"
        draft = buyer.clean(draft, state["language"], wording)
        if matrix_title := next((s for s in state["sections"] if buyer.is_matrix(s)), ""):
            rows = [m | {"evidence_ids": m["evidence"]} for m in matrix_from(state | {"draft": draft})]
            draft = buyer.with_matrix(draft, matrix_title, rows, state["language"])
        return {"draft": draft, "revisions": state.get("revisions", 0) + (1 if state.get("issues") else 0)}

    async def claims(state: State) -> State:
        text = buyer.buyer_text(state["draft"], state["requirements"], matrix_from(state), state["language"])
        prose = "\n".join(f"{h}\n{b}" for h, b in buyer.split_sections(text) if not buyer.is_matrix(h))
        now, read = passages(prose), state.get("claims_read", [])  # after a correction, only the passages that changed
        kept = [c for c in state.get("claims", []) if any(c["passage"] == p for _, p in now)]
        return {"claims": kept + find_claims(llm, usage, [p for p in now if p not in read], state.get("buyer", "")), "claims_read": now}

    async def reviewer(state: State) -> State:
        view = state | {"evidence": matrix_from(state)}  # the checks read sections and statuses from the matrix
        issues = review(state["draft"], view) + open_issues(state["draft"], view)
        issues += [f'No record supports "{c["quote"]}" ({c["why"]}): say only what the records show, or remove it.' for c in state.get("claims", [])]
        return {"issues": issues}

    def after_review(state: State) -> str:
        return "writer" if state["issues"] and state.get("revisions", 0) < MAX_REVISIONS else "approval"

    async def approval(state: State) -> State:
        # The person approves the buyer's version: the token is bound to it, and only it can reach the outbox.
        text = buyer.buyer_text(state["draft"], state["requirements"], matrix_from(state), state["language"])
        decision = interrupt({"draft": state["draft"], "buyer_draft": text, "evidence": state["evidence"],
                              "issues": state["issues"], "decision": state.get("decision", {})})
        token = (decision or {}).get("approval_token", "")
        if not token or submit_hub is None:
            return {"approved": False}
        result = await submit_hub.call("outbox__submit", {"tender_id": state["tender_id"], "draft": text,
                                                          "approval_token": token})
        submitted = json.loads(result)
        return {"approved": submitted.get("status") == "accepted", "submit_result": submitted}

    g = StateGraph(State)
    # Each step is one Langfuse observation when tracing is on; the reviewer is deterministic code, so it is traced
    # as an evaluator. The approval step is left out: its interrupt is how the graph is meant to stop.
    for name, fn, kind in (("reader", reader, "agent"), ("planner", planner, "agent"), ("researcher", researcher, "agent"),
                           ("fit", fit, "agent"), ("claims", claims, "evaluator"), ("qualify", qualify, "evaluator"), ("strategist", strategist, "agent"), ("writer", writer, "agent"), ("reviewer", reviewer, "evaluator")):
        g.add_node(name, observe.node(name, fn, kind))
    g.add_node("approval", approval)
    g.add_edge(START, "reader")
    g.add_edge("reader", "planner")
    g.add_edge("planner", "researcher")
    g.add_edge("researcher", "fit")
    g.add_edge("fit", "qualify")
    g.add_conditional_edges("qualify", lambda s: "strategist" if s["fit"]["verdict"] != "outside" or s.get("draft_anyway") else END,
                            {"strategist": "strategist", END: END})
    g.add_edge("strategist", "writer")
    g.add_edge("writer", "claims")
    g.add_edge("claims", "reviewer")
    g.add_conditional_edges("reviewer", after_review, {"writer": "writer", "approval": "approval"})
    g.add_edge("approval", END)
    return g.compile(checkpointer=InMemorySaver())


def matrix_from(state: dict) -> list[dict]:
    """One row per requirement; "covered" only where the draft gives the concrete element asked for (else "open")."""
    section = {r: p["title"] for p in state.get("plan", []) for r in p["req_ids"]}
    top = top_criterion(state.get("requirements", []), state.get("evidence", []))
    section |= {r: s for r, s in buyer.answered_in(state.get("draft", "")).items() if not top or r != top["id"]}
    matrix = [{"req_id": e["req_id"], "section": section.get(e["req_id"], ""), "status": e["status"],
               "evidence": e["evidence_ids"]} for e in state.get("evidence", [])]
    return substantiate(matrix, state.get("requirements", []), state.get("draft", ""))


async def run_multi(tender_id: str, llm, servers=None, draft_anyway: bool = True) -> RunResult:
    """Run the graph up to the human approval interrupt (evaluation never approves). Without `draft_anyway` it stops before
    the writing when the contract is not the firm's kind of work: finished, with a decision and no draft."""
    res = RunResult(tender_id=tender_id, model=llm.model)
    t0, usage = time.monotonic(), Usage()
    spec = tenders.get_specification(tender_id)  # orchestrator, not a model with tools
    if "error" in spec:
        res.error = spec["error"]
        return res
    srv = servers or all_servers()
    research_servers = {k: v for k, v in srv.items() if k in ("firm_kb", "compliance")}
    async with connect(research_servers) as hub:
        graph = build_graph(llm, hub, usage)
        config: Any = {"configurable": {"thread_id": f"{tender_id}-{time.time_ns()}"}}
        try:
            await graph.ainvoke({"tender_id": tender_id, "spec": spec["text"], "revisions": 0, "draft_anyway": draft_anyway}, config)
        except LLMError as exc:
            res.error = str(exc)[:300]
        state = graph.get_state(config)
        values = state.values
        res.interrupted = bool(state.next) and "approval" in state.next
        res.tool_calls = [{"name": c.name, "arguments": {k: str(v)[:80] for k, v in c.arguments.items()},
                           "ok": c.ok, "chars": c.chars} for c in hub.log]
    res.requirements = [{k: r[k] for k in ("id", "text", "mandatory", "points")} for r in values.get("requirements", [])]
    res.sections = values.get("sections", [])
    res.language = values.get("language", "")
    res.decision = values.get("decision", {})
    res.matrix = matrix_from(values)
    res.draft = values.get("draft", "")
    res.gaps = [e["req_id"] for e in values.get("evidence", []) if e["status"] == "gap"]
    res.claims = values.get("claims", [])
    res.finished = res.error is None and (bool(res.draft) or (values.get("fit") or {}).get("verdict") == "outside")
    res.revisions = values.get("revisions", 0)
    res.open_issues = values.get("issues", [])
    res.steps, res.input_tokens, res.output_tokens = usage.steps, usage.input, usage.output
    res.model = usage.model or res.model
    res.model_latency_s = usage.model_latency
    res.tokens_by_node = usage.by_node
    res.cost_usd = price(res.model, res.input_tokens, res.output_tokens)
    res.latency_s = round(time.monotonic() - t0, 1)
    return res
