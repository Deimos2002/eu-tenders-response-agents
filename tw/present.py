"""What the review app shows, in words a bid manager reads at a glance: a plain name for each requirement, the passage
that answers it, a line for each record behind it, and the sentences to check. Nothing here changes a draft."""
from __future__ import annotations

import re

from tw.buyer import split_sections
from tw.kb import get_record
from tw.qualify import REFERENCES, _plain, unclear
from tw.verify import REQ_ID, invented_partners, is_matrix, quoted

NAMES = [(name, re.compile(pattern, re.I)) for name, pattern in (
    ("SecNumCloud hosting", r"SecNumCloud"), ("ISO/IEC 20000-1 certificate", r"20000-1"), ("ISO 14001 certificate", r"14001"),
    ("24/7 security operations centre", r"\bSOC\b"), ("Health data hosting (HDS)", r"\bHDS\b"),
    ("Similar past projects", r"trois références|three references"), ("Named lead and CVs", r"dix ans|ten years"),
    ("Personal data (GDPR)", r"RGPD|GDPR"), ("Handover at the end", r"réversibilité|reversibility"),
    ("ISO 27001 certificate", r"27001"), ("Moving applications to the cloud", r"cloud public|public cloud"),
    ("Agile delivery", r"\bagile\b"), ("Logins and access rights", r"fédération d'identité|identity federation"),
    ("Application maintenance", r"\(TMA\)|application maintenance"), ("Data platforms", r"plateformes de données|data platforms"),
    ("Accessibility (RGAA)", r"RGAA"), ("Eco-design", r"RGESN"))]
LABEL = re.compile(r"^award criterion\b[^:.]*[:.]\s*|\s*\((?:weight )?\d+ (?:points|%)\)|\s*\(\d+ ?%\)|[\s.]+$", re.I)
TAGS = re.compile(r"\s*\[(?:(?:R-\d+|(?:REF|CV|MET|CERT|PART)-[A-Z0-9]+|FIRM)[,; ]*)+\]")


def short_name(requirement: dict, status: str) -> str:
    """"Similar past projects" for a sentence of thirty words; a scored criterion keeps the buyer's own title when it is short."""
    if unclear(requirement):
        return "Criterion we can't see"
    if status == "out_of_scope":
        return "Price"
    if requirement.get("points"):
        title = LABEL.sub("", requirement["text"])
        if title.startswith("Assessed on the basis"):
            return "Quality of the response"
        title = re.split(r"[:;,]\s", title)[0]
        return title if len(title) <= 90 else title[:80].rsplit(" ", 1)[0] + "\u2026"
    return next((name for name, pattern in NAMES if pattern.search(requirement["text"])), "Other requirement")


def record_line(record_id: str) -> dict[str, str] | None:
    """{"name", "detail"} of a record, as one would say it."""
    r = get_record(record_id)
    if r is None:
        return None
    if record_id.startswith("REF-"):
        return {"name": f"{r['client_type']}, {r['year']}",
                "detail": f"{r['outcome'][0].upper()}{r['outcome'][1:]}. {', '.join(r['services'])}. {r['duration_months']} months, "
                          f"{r['team_size']} people, €{r['value_eur']:,}."}
    if record_id.startswith("CV-"):
        return {"name": r["name"].replace(" (fictional)", ""), "detail": f"{r['role'][0].upper()}{r['role'][1:]}, {r['years']} years. Skills: {', '.join(r['skills'])}."}
    if record_id.startswith("CERT-"):
        return {"name": f"{r['name']} certificate", "detail": f"Valid until {r['valid_until']}. Covers {r['scope']}."}
    if record_id.startswith("MET-"):
        topic = r["topic"].removeprefix("house standard: ")
        return {"name": f"How the firm works: {topic}", "detail": r["summary"]}
    if record_id.startswith("PART-"):
        return {"name": "Partner", "detail": f"{r['role'][0].upper()}{r['role'][1:]}. {r['note'][0].upper()}{r['note'][1:]}."}
    return {"name": r["name"], "detail": f"{r['headcount']} people, founded in {r['founded']}, offices in {', '.join(r['offices'])}."}


def _blocks(draft: str) -> list[tuple[str, str]]:
    """(section, block) for each paragraph, list or table of the prose, each block word for word as in the draft."""
    return [(head, b.strip()) for head, body in split_sections(draft) if not is_matrix(head)
            for b in re.split(r"\n\s*\n", body) if b.strip()]


# What a paragraph talks about when it answers a requirement of that name, in French and in English.
TOPICS = {name: re.compile(pattern, re.I) for name, pattern in {
    "Personal data (GDPR)": r"RGPD|GDPR|article 28|données personnelles|données à caractère personnel|personal data|\bDPO\b|sous-traitant|processor|violation|breach",
    "Handover at the end": r"réversibilité|reversibility|fin de (?:marché|contrat)|end of (?:the )?contract|exit|handover|sortant|plan de sortie",
    "ISO 27001 certificate": r"27001|\bISMS\b|\bSMSI\b|certifi\w+",
    "Moving applications to the cloud": r"migr\w+|cloud public|public cloud|bascul\w+|cutover|\bcloud\b|landing zone",
    "Agile delivery": r"\bagile\b|sprints?|scrum|backlog|itérati\w+|iterati\w+|rétrospective|retrospective|product owner",
    "Logins and access rights": r"\bSSO\b|\bOIDC\b|\bSAML\b|fédération|federation|authentification|authentication|\bMFA\b|provisioning|habilitations?|Keycloak|identités|identity",
    "Application maintenance": r"\bTMA\b|maintenance corrective|maintenance évolutive|corrective|évolutive|evolutive|application maintenance|correctifs?|bug fix\w*",
    "Named lead and CVs": r"responsable de prestation|service lead|ans d'expérience|years|suppléante?|deputy|profils?|profiles?",
    "Data platforms": r"données|data platform|\bETL\b|\bELT\b|pipelines?|dashboards?|entrepôt|warehouse|data quality|datasets?",
    "Accessibility (RGAA)": r"RGAA|WCAG|accessibilité|accessibility|lecteurs? d'écran|screen readers?",
    "Eco-design": r"RGESN|éco-?conception|eco-?design|numérique responsable|responsible digital|poids des pages|page weight",
}.items()}


def passage(requirement: dict, row: dict, draft: str) -> str:
    """The block of the draft that answers a requirement: the one that talks about it most, "" when no single one does.

    Its tags alone do not say: the model often lists every id of a section on its last paragraph.
    """
    blocks, text = _blocks(draft), _plain(requirement["text"])
    name = short_name(requirement, row["status"])
    kind = "REF" if REFERENCES.search(text) else "CV" if name == "Named lead and CVs" else ""
    if kind and (tables := [t for _, t in blocks if t.startswith("|") and f"{kind}-" in t]):
        return max(tables, key=lambda t: len(set(re.findall(rf"{kind}-\w+", t))))
    tagged = set()
    for i, (_, block) in enumerate(blocks):
        if requirement["id"] in REQ_ID.findall(block):
            while i and not TAGS.sub("", blocks[i][1]).strip():  # only ids: they tag what stands above them
                i -= 1
            tagged.add(i)
    words = list(dict.fromkeys(w[:6] for w in re.findall(r"\w{5,}", _plain(name).lower()) if not w.startswith("propos")))
    best, score = "", 0.0
    for i, (head, block) in enumerate(blocks):
        said = TAGS.sub("", block)
        title = said[:110].split("\n")[0].lower()
        if topic := TOPICS.get(name):
            about = 2 * len({m.lower() for m in topic.findall(said)}) + 5 * len({m.lower() for m in topic.findall(title)})
            if not about:
                continue
            about -= 3 * (said[0] in "#|" and not topic.search(title))  # a table, or under a heading about something else
        else:  # a criterion: the paragraph that carries its title. Without one the whole response answers it.
            hits = [w in _plain(title) for w in words]
            if said[:1] not in ("#", "*") or len(said) < 150 or not any(hits) or (sum(hits) < 2 and sum(hits) < 0.6 * len(hits)):
                continue
            about = 12 * sum(hits) / len(hits)
        s = about + 3 * (i in tagged) + sum(e in block for e in row.get("evidence", [])) + 2 * (row.get("section", "") in head) + min(len(said), 600) / 600
        if s > score:
            best, score = block, s
    return best


def warnings(draft: str, claims: list[dict]) -> list[dict]:
    """Sentences about the firm that its records do not support, each with the block it stands in."""
    blocks = [b for _, b in _blocks(draft)]
    found = [{"quote": TAGS.sub("", p["sentence"]).strip(" *"), "why": "No record names this partner or supplier."} for p in invented_partners("\n\n".join(blocks))]
    seen = [f["quote"] for f in found]
    found += [c for c in claims if not any(quoted(c["quote"], q) or quoted(q, c["quote"]) for q in seen)]
    out = []
    for f in found:
        block = next((b for b in blocks if quoted(f["quote"], TAGS.sub("", b))), None)
        if block:  # an edit that removed the sentence settled it
            out.append({"quote": f["quote"], "why": f["why"], "passage": block})
    return out


def question(requirement: dict, status: str, language: str) -> str:
    """A question for the buyer, ready to send: may a partner meet what the firm lacks, or how is a criterion scored?"""
    text, french = requirement["text"].rstrip("."), language == "FRA"
    if status == "gap":
        return (f"Bonjour, le cahier des charges demande : « {text} ». Cette exigence peut-elle être remplie par un sous-traitant ou un "
                "cotraitant du candidat ? Si oui, quels justificatifs faut-il joindre à l'offre ?") if french else (
                f'Hello, the specification asks: "{text}". May a subcontractor or a consortium partner of the tenderer meet this '
                "requirement? If so, which documents should be attached to the tender?")
    if status == "unclear":
        points = f" ({requirement['points']} points)" if requirement.get("points") else ""
        return (f"Bonjour, un critère d'attribution{points} renvoie à un autre document : « {text} ». Pouvez-vous nous indiquer ce qui est "
                "noté et où le trouver ?") if french else (
                f'Hello, one award criterion{points} refers to another document: "{text}". What is scored, and where can we find it?')
    return ""


CODES = r"(?:R-\d+|(?:REF|CV|MET|CERT|PART)-[A-Z0-9]+)"


def plain(text: str) -> str:
    """A reason the model gave, without codes: those in parentheses go, any other becomes the record's name."""
    text = re.sub(rf"\s*\((?:refs? )?{CODES}(?:\s*(?:,|;|/|and)\s*{CODES})*\)(?=(\w?))", lambda m: " " if m[1] else "", text)
    text = re.sub(rf"\(({CODES})(?:\s*,\s*{CODES})*[,;:]?\s+", "(", text)
    names = {"MET": "the firm's house standard", "PART": "its cloud hosting partner"}
    text = re.sub(rf"(?i)\b(?:the firm's )?house (?:standard|rule)s? ({CODES})", r"\1", text)
    text = re.sub(r"CV-\d{2}(?= (?:shows?|lists?|names?|records?|says?|states?|exists?|does|holds?)\b)", lambda m: f"{(record_line(m[0]) or {'name': 'This person'})['name']}'s CV", text)
    text = re.sub(CODES, lambda m: names.get(m[0].split("-")[0]) or (record_line(m[0]) or {"name": "a requirement"})["name"], text)
    return text[:1].upper() + text[1:]


def lacking(fit: dict | None) -> list[dict[str, str]]:
    """The main parts of the work nobody can do, with the reason. A certificate is not work: it is among the blockers."""
    return [{"item": plain(i["item"]), "why": plain(i["why"])} for i in (fit or {}).get("items", [])
            if i["main"] and i["who"] == "nobody" and not re.search(r"\bISO\b|certif", i["item"], re.I)]


def team(draft: str) -> list[str]:
    """Names of the people the draft puts on the contract."""
    text = "\n".join(b for _, b in _blocks(draft))
    return [line["name"] for i in sorted(set(re.findall(r"\bCV-\d+\b", text))) if (line := record_line(i))]


def cited(rows: list[dict], fit: dict | None) -> dict[str, dict[str, str]]:
    ids = {e for r in rows for e in r.get("evidence", [])} | {i for item in (fit or {}).get("items", []) for i in item["record_ids"]}
    return {i: line for i in sorted(ids) if (line := record_line(i))}

