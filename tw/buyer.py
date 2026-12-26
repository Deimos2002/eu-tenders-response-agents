"""The buyer's version of a draft, and the deterministic checks it must pass before it can leave the firm.

The writer's draft is the internal review view: it cites knowledge-base records ([REF-007]), tags the requirements
it answers ([R-04]) and lists every requirement's status in the compliance matrix, because the grounding checks
and the reviewer need all of that. The buyer sees none of it. buyer_text() renders the buyer's version: ids
removed, lines about blocked requirements dropped, and the matrix replaced by a table of where each requirement
is answered. leaks(), admissions() and french_issues() check what is left. No LLM involved.
"""
from __future__ import annotations

import re

from tw.kb import fold
from tw.verify import CITATION, FIRST_PERSON, NEGATION, REQ_ID, is_matrix, split_sections

ID = r"(?:R-\d{2}|REF-\d{3}|CV-\d{2}|CERT-[A-Z0-9]+|NOCERT-[A-Z0-9]+|MET-\d{3}|PART-\d{2}|FIRM)"
IDS = rf"{ID}(?:\s*(?:,|;|/|–|-|\bet\b|\band\b|\bà\b|\bto\b)?\s*{ID})*"
BRACKETED = re.compile(rf"\s*\[\s*{IDS}\s*\](?:\s*,?\s*\[\s*{IDS}\s*\])*")
# A pointer to records and nothing else: "(REF-003)", "(voir CV-01)", "(liste jointe en CV-08 à CV-12)".
PARENTHESISED = re.compile(rf"\s*\(\s*(?:(?:\w+\s+){{0,3}}(?:voir|see|cf\.?|preuves?|evidence|en|in)\s*:?\s*)?{IDS}\s*\)")
# "Addressing R-07." / "Addressing R-04 and R-08." / "Réponse à R-03." at the start of a line.
ADDRESSING = re.compile(rf"^(\s*(?:[-*]\s+)?)(?:addressing|en réponse à|réponse à|concernant)\s+{IDS}\s*[.:]\s*", re.I | re.M)
GAP_WORD = re.compile(r"\bgaps?\b", re.I)


def merge_sections(old: str, new: str, required: list[str]) -> str:
    """`old` with the sections that `new` returns replaced; a section it did not have goes before the matrix. A `new`
    that holds every required section is a whole draft and replaces `old` (a rewrite in the other language)."""
    changed = {fold(h.lstrip("# ")): (h, b.rstrip() + "\n\n") for h, b in split_sections(new) if h}
    if all(any(fold(s) in title for title in changed) for s in required if not is_matrix(s)):
        return new
    parts = [changed.pop(fold(h.lstrip("# ")), (h, b)) if h else (h, b) for h, b in split_sections(old)]
    at = next((i for i, (h, _) in enumerate(parts) if h and is_matrix(h)), len(parts))
    parts[at:at] = changed.values()
    return "".join(h + b for h, b in parts)


STATUS_FR = {"covered": "couvert", "partial": "partiel", "gap": "non couvert", "out_of_scope": "hors périmètre"}


def with_matrix(draft: str, title: str, evidence: list[dict], language: str) -> str:
    """`draft` with its compliance matrix written from the evidence records, replacing any the writer wrote."""
    prose = "".join(h + b for h, b in split_sections(draft) if not is_matrix(h)).rstrip()
    rows = [f"- {e['req_id']}: {STATUS_FR.get(e['status'], e['status']) if language == 'FRA' else e['status']}"
            + (f" [{', '.join(e['evidence_ids'])}]" if e["evidence_ids"] else "") for e in evidence]
    return f"{prose}\n\n## {title}\n" + "\n".join(rows) + "\n"


def requirement_lines(draft: str, req_id: str) -> str:
    """The paragraphs of the draft that answer `req_id` (a tag on a paragraph's first line covers the list after
    it), outside the compliance matrix."""
    return "\n\n".join(block for head, body in split_sections(draft) if not is_matrix(head)
                       for block in re.split(r"\n\s*\n", body) if req_id in REQ_ID.findall(block))


def _strip_ids(line: str) -> str:
    line = ADDRESSING.sub(r"\1", line)
    line = BRACKETED.sub("", line)
    line = PARENTHESISED.sub("", line)
    line = re.sub(r"[ \t]+([.,;:])", r"\1", line)
    return re.sub(r"[ \t]{2,}", " ", line).rstrip()


def _matrix_table(requirements: list[dict], matrix: list[dict], language: str) -> str:
    """Where each requirement is answered, in the buyer's own wording; blocked requirements are not listed."""
    fr = language == "FRA"
    rows = {m["req_id"]: m for m in matrix}
    out = ["| Exigence | Réponse |" if fr else "| Requirement | Response |", "|---|---|"]
    for r in sorted(requirements, key=lambda r: r["id"]):
        m = rows.get(r["id"], {})
        if m.get("status") == "out_of_scope":
            where = "Offre financière" if fr else "Financial offer"
        elif m.get("status") in ("covered", "partial", "open") and m.get("section"):
            where = f"Voir la section « {m['section']} »" if fr else f"See section “{m['section']}”"
        else:
            continue
        text = re.sub(r"[ \t]{2,}", " ", REQ_ID.sub("", _strip_ids(r["text"]))).replace("|", "/").strip()
        out.append(f"| {text} | {where} |")
    return "\n".join(out)


def buyer_text(draft: str, requirements: list[dict], matrix: list[dict], language: str = "FRA") -> str:
    """The draft as the buyer receives it: no record or requirement ids, no line about a blocked requirement, and
    the compliance matrix rewritten as a table of where each requirement is answered."""
    # Blocked: a pass/fail requirement the firm cannot meet. A scored criterion is always answered, whatever its status.
    passfail = {r["id"] for r in requirements if r.get("mandatory") and not r.get("points")}
    blocked = {m["req_id"] for m in matrix if m.get("status") == "gap" and m["req_id"] in passfail}
    out = []
    for head, body in split_sections(draft):
        if head and is_matrix(head):
            out.append(f"{head}\n\n{_matrix_table(requirements, matrix, language)}\n")
            continue
        lines = []
        for line in body.splitlines():
            tagged = set(REQ_ID.findall(line))
            if tagged and tagged <= blocked:
                continue  # a line that only answers a blocked requirement belongs to the bid manager
            stripped = _strip_ids(line)
            if stripped.strip() or not line.strip():
                lines.append(stripped)
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")
        out.append(f"{head}\n{text}\n" if head else f"{text}\n")
    return "\n".join(out).strip() + "\n"


def leaks(text: str) -> list[str]:
    """Internal identifiers and the word "gap" in buyer text: anything here fails the draft."""
    found = set(CITATION.findall(text)) | set(REQ_ID.findall(text)) | {m.lower() for m in GAP_WORD.findall(text)}
    return sorted(found)


# A sentence admits a shortfall when it names one outright, or when it says for the firm that it does not hold a
# certification, a reference, a turnover or a requirement. Accent-folded.
SHORTFALL = re.compile(r"\b(?:ecart|lacune|gap|non[- ]conform\w*|shortfall|ne repond pas|does not meet|do not meet)\b"
                       r"|\b(?:absence|faute) d\w* (?:certification|qualification|reference|accreditation)"
                       r"|\b(?:lacks?|lacking)\b|\bpas (?:encore )?(?:de )?certifi|\bnot (?:yet )?certified")
CAPABILITY = re.compile(r"certifi|accredit|qualifi|\biso\b|\bhds\b|secnumcloud|passi|reference|chiffre d'affaires|turnover|revenue"
                        r"|exigence|requirement")


def admissions(text: str) -> list[str]:
    """Sentences of buyer text that tell the buyer the firm does not meet something."""
    out = []
    for sentence in (s.strip() for s in re.split(r"(?<=[.!?;])\s+|\n+", text) if s.strip()):
        s = fold(sentence).replace("’", "'")
        clauses = re.split(r"[,;:()]", s)  # "(not hosting)" limits a scope; it does not deny a capability
        denied = any(NEGATION.search(c) and CAPABILITY.search(c) for c in clauses)
        if SHORTFALL.search(s) or (denied and FIRST_PERSON.search(s)):
            out.append(sentence[:300])
    return out


# Common words of a French technical response, correctly accented. A word whose accent-folded form matches one of
# these but is spelled differently has lost an accent ("reversibilité", "securite").
ACCENTED = """
accès activité activités adaptée adaptées adaptés après assurée assurées assurés
capacité capacités caractéristiques cohérence comité comités compétence compétences conformément
conformité continuité coût coûts critère critères déjà délai délais démarche démarches
démonstration démonstrations déploiement déploiements désignée détaillée développement
disponibilité données durée écoconception éco-conception efficacité élaboration élaborée énergie
équipe équipes étape étapes évolution évolutions évolutive évolutives expérience expériences fédération
fiabilité générale gérer identité identités intégration intégrité itération itérations 
méthode méthodes méthodologie métier métiers modèle modèles numérique opérationnel opérationnelle
opérationnels opérationnelles période périodes périmètre pérennité planifiée précis précise première
premières présentée prévu prévue prévues prévus priorité priorités procédure procédures
proposée proposées qualité réalisation réalisée réalisées réalisés référence références
réglementaire réponse réponses responsabilité réunion réunions réversibilité rôle rôles
sécurité sécurisée sélection spécifique spécifiques stratégie système systèmes
sûreté traçabilité vérification vérifications
""".split()
_ACCENTED = {fold(w): w for w in ACCENTED}
# English terms with a standard French equivalent in a public-procurement response.
ANGLICISMS = {
    "reporting": "compte rendu mensuel ou rapport d'activité", "backlog": "carnet de produit ou stock de demandes",
    "kick-off": "réunion de lancement", "kickoff": "réunion de lancement", "deliverable": "livrable",
    "deliverables": "livrables", "roadmap": "feuille de route", "workshop": "atelier", "workshops": "ateliers",
    "meeting": "réunion", "meetings": "réunions", "feedback": "retour d'expérience", "best practices": "bonnes pratiques",
    "timeline": "calendrier", "scope": "périmètre", "staffing": "constitution de l'équipe", "skills": "compétences",
    "team": "équipe", "manager": "responsable", "project manager": "chef de projet",
    "engagement director": "directeur de mission", "steering committee": "comité de pilotage", "follow-up": "suivi",
    "dashboard": "tableau de bord", "onboarding": "intégration", "handover": "passation", "monitoring": "supervision",
    "tooling": "outillage", "knowledge transfer": "transfert de connaissances", "on-call": "astreinte",
    "lead": "responsable", "definition of done": "définition de « terminé »", "process": "processus",
    "reversibility": "réversibilité", "consulting": "conseil",
}
REGISTER = {"certif.": "« certification »"}


# The terms code can replace without the writer: same gender and no elision ("le backlog" -> "le carnet de produit").
# The others change the words around them ("le monitoring" -> "la supervision") and stay with the writer.
SAFE_TERMS = [("backlog", r"incident\s+backlog|backlog\s+(?:d['’]\s?)?incidents?", "stock d'incidents"),
              ("backlog", r"(?:product )?backlog(?=\s+(?:des?|du|d['’]))(?!\s+de produit)", "carnet"),
              ("backlog", r"(?:product )?backlog(?:\s+(?:de )?produit)?", "carnet de produit"),
              ("reporting", "reporting", "compte rendu"), ("deliverable", "deliverable", "livrable"),
              ("deliverables", "deliverables", "livrables"), ("dashboard", "dashboard", "tableau de bord")]


def _like(word: str, model: str) -> str:
    """`word` with the capitals of `model`."""
    return word.upper() if len(model) > 1 and model.isupper() else word[0].upper() + word[1:] if model[0].isupper() else word


def fix_french(text: str, buyer_wording: str = "") -> str:
    """The corrections of french_issues() that have one right answer, made without a model call."""
    def accent(m: re.Match) -> str:
        right = _ACCENTED.get(fold(m.group()))
        return _like(right, m.group()) if right and m.group().lower() != right else m.group()

    text = re.sub(r"[A-Za-zÀ-ÿ]+(?:-[A-Za-zÀ-ÿ]+)*", accent, text)
    for term, pattern, french in SAFE_TERMS:
        if not re.search(rf"(?<![\w-]){term}(?![\w-])", buyer_wording.lower()):
            text = re.sub(rf"(?<![\w-])(?<!\()(?:{pattern})(?![\w-])", lambda m, fr=french: _like(fr, m.group()), text, flags=re.I)
    return text


def french_issues(text: str, buyer_wording: str = "") -> list[str]:
    """Missing accents, English terms with a standard French equivalent, and abbreviations out of register. A term the
    buyer's own requirements use, or one glossed in parentheses after its French equivalent, is accepted."""
    out = []
    for word in dict.fromkeys(re.findall(r"[A-Za-zÀ-ÿ]+(?:-[A-Za-zÀ-ÿ]+)*", text)):
        right = _ACCENTED.get(fold(word))
        if right and word.lower() != right:
            out.append(f"« {word} » : écrire « {right} »")
    # Certification titles keep their English name ("ISO 27001 Lead Implementer").
    low = re.sub(r"\blead (?:implementer|auditor)\b", "", text.lower())
    theirs = buyer_wording.lower()
    for term, french in ANGLICISMS.items():
        word = rf"(?<![\w-]){re.escape(term)}(?![\w-])"
        if re.search(word, theirs):
            continue
        if re.search(word, re.sub(rf"\(\s*{word}\s*\)", "", low)):
            out.append(f"« {term} » : écrire « {french} »")
    out += [f"« {sym} » : écrire {french}" for sym, french in REGISTER.items() if sym in low]
    return out
