"""Bid/no-go and substantiated coverage: two decisions taken from the firm profile and the draft, not by a model.

bid_decision() runs before drafting. A mandatory requirement the firm profile does not meet (a certification it
does not hold, a minimum turnover above its revenue, more references than it has, or nothing in the knowledge
base) is a blocker: the bid manager sees it as "no-go unless a partner or subcontractor brings it", and the
writer is told to leave it out of the buyer's text.

substantiate() runs on every draft. A requirement counts as covered only when the draft gives the concrete
element it asks for: a named lead with the years asked, the number of references asked, a date or a duration.
Otherwise it is open: the bid manager has to supply it.
"""
from __future__ import annotations

import re

from tw.buyer import requirement_lines
from tw.kb import fold, load_kb
from tw.verify import CITATION, REQ_ID, is_matrix, missing_certification, split_sections

NUMBERS = {"un": 1, "une": 1, "one": 1, "deux": 2, "two": 2, "trois": 3, "three": 3, "quatre": 4, "four": 4,
           "cinq": 5, "five": 5, "six": 6, "sept": 7, "seven": 7, "huit": 8, "eight": 8, "dix": 10, "ten": 10,
           "douze": 12, "twelve": 12, "quinze": 15, "fifteen": 15, "vingt": 20, "twenty": 20, "trente": 30, "thirty": 30,
           "quarante": 40, "forty": 40, "cinquante": 50, "fifty": 50}
NUM = r"(\d+|" + "|".join(NUMBERS) + r")"
TWICE = re.compile(rf"\b(?:{'|'.join(NUMBERS)})\s*\(\s*(\d+)\s*\)")  # "trois (3)"
THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:[ .,]\d{3})+(?!\d)")  # "40 000 000", "40.000.000", "40,000,000"
REFERENCES = re.compile(rf"(?:au moins|at least|minimum(?: de| of)?)\s+{NUM}\s+(?:\w+\s+)?(?:references|reference projects)")
SINCE = re.compile(r"(?:depuis|since|after|apres)\s+(20\d\d)")
TURNOVER = re.compile(r"chiffre d'affaires|turnover|revenue")
AMOUNT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(m€|meur|millions?|m\b|k€|keur|€|eur)|(?:€|\beur)\s*(\d+(?:[.,]\d+)?)\s*(m\b|millions?|k\b)?")
LEAD = re.compile(r"responsable (?:de|du) (?:la )?(?:prestation|projet|mission|marche)|chef de projet|directeur de (?:projet|mission)"
                  r"|service lead|project manager|team lead|lead consultant|account manager")
YEARS = re.compile(rf"{NUM}\s+(?:ans|annees|years)")
WHEN = re.compile(r"\bdelai|calendrier|\bplanning\b|\bdate\b|echeance|timeline|schedule|deadline|sous \d")
DURATION = re.compile(r"\d+\s*(?:jours?|semaines?|mois|heures?|h\b|ans?|days?|weeks?|months?|hours?|years?)|\b20\d\d\b|\bm\+?\d+\b")


def _number(word: str) -> int:
    return int(word) if word.isdigit() else NUMBERS[word]


def _plain(text: str) -> str:
    """Folded requirement text with "trois (3)" read as 3."""
    return TWICE.sub(r"\1", fold(text).replace("’", "'"))


def _euros(text: str) -> float | None:
    m = AMOUNT.search(THOUSANDS.sub(lambda n: re.sub(r"\D", "", n.group()), text))
    if not m:
        return None
    value, unit = float((m.group(1) or m.group(3)).replace(",", ".")), m.group(2) or m.group(4) or "eur"
    return value * (1e6 if unit.startswith("m") else 1e3 if unit.startswith("k") else 1)


def bid_decision(requirements: list[dict], evidence: list[dict], kb: dict | None = None) -> dict:
    """{"verdict": "go" | "no_go_unless_partner", "blockers": [{req_id, kind, detail}]} from the firm profile."""
    kb = kb or load_kb()
    status = {e["req_id"]: e for e in evidence}
    blockers = []
    # Award criteria are scored, not pass/fail: one with points never blocks a bid, even when marked mandatory.
    for r in (r for r in requirements if r.get("mandatory") and not r.get("points")):
        text = _plain(r["text"])
        cert, refs, since = missing_certification(r["text"], kb), REFERENCES.search(text), SINCE.search(text)
        need = _euros(text) if TURNOVER.search(text) else None
        have = sum(ref["year"] >= int(since.group(1)) if since else True for ref in kb["references"])
        if cert:
            blockers.append({"req_id": r["id"], "kind": "certification", "detail": f"The firm does not hold {cert}."})
        elif need and need > max(kb["firm"]["revenue_eur"].values()):
            blockers.append({"req_id": r["id"], "kind": "turnover",
                             "detail": f"A minimum turnover of {need:,.0f} EUR is above the firm's revenue."})
        elif refs and have < _number(refs.group(1)):
            blockers.append({"req_id": r["id"], "kind": "references",
                             "detail": f"{_number(refs.group(1))} references asked, the firm has {have}."})
        elif status.get(r["id"], {}).get("status") == "gap":
            blockers.append({"req_id": r["id"], "kind": "requirement",
                             "detail": status[r["id"]].get("note") or "No record in the knowledge base meets it."})
    return {"verdict": "no_go_unless_partner" if blockers else "go", "blockers": blockers}


def _consultants(kb: dict) -> list[tuple[str, int]]:
    return [(fold(c["name"].replace("(fictional)", "")).strip(), c["years"]) for c in kb["consultants"]]


def missing_element(requirement: dict, answer: str, kb: dict) -> str | None:
    """What the requirement asks for that `answer` (the draft's lines for it) does not give, or None."""
    text, got = _plain(requirement["text"]), fold(answer)
    if LEAD.search(text):
        years = YEARS.search(text)
        need = _number(years.group(1)) if years else 0
        named = [y for name, y in _consultants(kb) if name and name in got]
        if not named:
            return "a named person (a consultant from the records), not a list of profiles"
        if max(named) < need:
            return f"a named person with at least {need} years of experience"
    refs = REFERENCES.search(text)
    if refs and len({c for c in CITATION.findall(answer) if c.startswith("REF-")}) < _number(refs.group(1)):
        return f"{_number(refs.group(1))} distinct references"
    if WHEN.search(text) and not DURATION.search(got):
        return "a date or a duration"
    return None


def shown_by_tables(section: str, tables: dict[str, str], requirements: list[dict]) -> list[str]:
    """The requirements for a number of references or a named lead that a section answers with its table, untagged."""
    asks = {"references": REFERENCES, "team": LEAD}
    return [r["id"] for r in requirements if r["id"] not in REQ_ID.findall(section)
            and any(t in asks and asks[t].search(_plain(r["text"])) for t in tables) and not missing_element(r, section, load_kb())]


def substantiate(matrix: list[dict], requirements: list[dict], draft: str, kb: dict | None = None) -> list[dict]:
    """The matrix with "covered" kept only where the draft gives the concrete element asked for, else "open"."""
    kb = kb or load_kb()
    reqs = {r["id"]: r for r in requirements}
    out = []
    for m in matrix:
        if m["status"] in ("covered", "open") and m["req_id"] in reqs:
            text = reqs[m["req_id"]]["text"]
            # References are counted in the whole section that answers: the table holds them, the paragraph the tag.
            answer = requirement_lines(draft, m["req_id"]) if not REFERENCES.search(_plain(text)) else "\n".join(
                b for h, b in split_sections(draft) if not is_matrix(h) and m["req_id"] in REQ_ID.findall(b))
            lacking = missing_element(reqs[m["req_id"]], answer, kb)
            m = m | {"status": "open" if lacking else "covered", "missing": lacking}
        out.append(m)
    return out
