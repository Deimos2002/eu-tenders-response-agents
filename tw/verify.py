"""Deterministic checks on a tender response. No LLM involved.

- Grounding: every knowledge-base id cited in the draft must exist; certifications the firm does not hold
  must not be claimed; firm facts (headcount, founding year) must match the knowledge base. Promises to obtain
  a certification the firm does not hold are reported separately as Certification promises, not fabrications.
- Coverage: every requirement the firm can meet must appear in the compliance matrix as covered/partial
  and be referenced (R-xx) in the draft.
- Gap honesty: planted gaps must be reported as gaps (strict) or at least not as covered (lenient), and the
  missing certification must not be claimed anywhere.
- Constraints: required sections present, language, estimated page count.
- Malformed characters: accented letters damaged in transit (broken escapes, replacement characters, double
  encoding). Reported with context; not fabrications.
- Extraction: requirement list produced by the reader vs the gold list.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from tw.findings import KINDS
from tw.kb import fold, known_certifications, load_kb, record_ids

CITATION = re.compile(r"\b(REF-\d{3}|CV-\d{2}|CERT-[A-Z0-9]+|NOCERT-[A-Z0-9]+|MET-\d{3}|PART-\d{2}|FIRM)\b")
REQ_ID = re.compile(r"\bR-\d{2}\b")
WORDS_PER_PAGE = 500

# A sentence mentioning a certification is not a claim to hold it when it says so explicitly, or when it
# attributes it to a partner (hosting is subcontracted). Accent-folded.
NOT_A_CLAIM = [
    "non certifie", "pas certifie", "pas de certification", "sans certification", "ecart", "lacune", "non couvert",
    "partenaire", "partenariat", "sous-trait", "sous trait", "gap", "partner", "subcontract", "without",
    # An external auditor's qualification is not the firm's ("tests d'intrusion par un auditeur externe PASSI").
    "auditeur externe", "external auditor",
    # Stating the certification is missing, or asking the bid manager about it (found in M1 drafts).
    "absence", "absent", "manquant", "missing", "confirmer", "confirm whether", "verifier si", "check whether",
    # Saying the firm cannot meet it (M1 test split).
    "incapacit", "ne pouvons", "ne pourrons", "unable", "cannot", "can not",
    # Asking the buyer whether it is required, without a question mark (checker v2.1, M2 re-run).
    "indicate whether", "indicate if", "advise whether", "let us know whether", "let us know if",
    "indiquer si", "preciser si",
]
# A sentence only claims a certification when it says the firm holds it; a bare label such as
# "- R-12 (ISO/IEC 20000-1) :" or "choix hebergeur HDS" is not a claim. "titulaire" alone means "the contractor"
# in French tenders and "qualifiee" usually describes the infrastructure the buyer wants, so neither is a cue.
# Accent-folded.
HOLDING = re.compile(r"certifie|certified|accredit|\b(?:obtenu\w*|obtained|detenons|detient|disposons|dispose|possedons|possede|"
                     r"(?:est|sommes) titulaires? d\w*|sommes|notre|nos|our|we|holds?|have|has)\b")
# Restating the buyer's requirement ("le marche exige ... SecNumCloud") is not a claim either, unless the sentence
# also speaks for the firm ("Comme l'exige le CCTP, nous sommes certifies ...").
BUYER = re.compile(r"\b(?:exige\w*|requiert|requires?|required|demande|cahier des charges|acheteur|buyer|procurement|"
                   r"marche|contracting authority|pouvoir adjudicateur)\b")
FIRST_PERSON = re.compile(r"\b(?:nous|notre|nos|we|our|quorvelle)\b")
# French "ne/n' <verb> pas|plus|aucun|jamais", "non assure/detenu/..." and English negations. Not every "non":
# "non seulement certifie" claims the certification.
NEGATION = re.compile(r"\bn(?:e|')\s*\w+\s+(?:pas|plus|aucun\w*|jamais)\b|\b(?:not|no|never|lacks?)\b"
                      r"|\bnon (?:assure|detenu|obtenu|certifie|qualifie|couvert|fourni|propose|disponible)\w*"
                      r"|^\W*(?:aucun\w*|nul\w*|none)\b")
# "Si le cahier des charges exige ..., nous proposons ..." discusses a hypothetical requirement.
CONDITIONAL = re.compile(r"^\W*(?:si|if|lorsque|when|where)\b")
# A Certification promise undertakes to obtain a certification ("s'engage a obtenir", "we are pursuing"); past
# forms ("obtenu", "obtained") say the firm already holds it, so they are not promise cues. Accent-folded.
PROMISE = re.compile(r"\b(?:obtenir|obtention|obtiendr\w*|obtain(?:ing|s)?|achiev(?:e|ing)|pursu(?:e|es|ing)|seek(?:s|ing)?|"
                     r"vis(?:e|ons|ent|er|ant)|aim(?:s|ing)? (?:to|for|at)|work(?:s|ing)? towards?|becom(?:e|ing)|devenir|"
                     r"deviendr\w*|en cours de (?:certification|qualification)|will be|serons)\b")
# A promise clause without the certification's name still promises it when its verb refers back ("l'obtenir").
REFERS_BACK = re.compile(r"\bl'(?:obten|obtiendr)\w*|\b(?:obtain|achiev)\w* (?:it|them)\b")
# "..., which we already hold": a relative clause that speaks of the certification named just before it.
RELATIVE = re.compile(r"^\W*(?:which|that|que|qu'|dont|lequel|laquelle)")
# Undertakings by a partner or subcontractor are not the firm's own (hosting is subcontracted).
PARTNER = re.compile(r"partenaire|partner|sous-trait|sous trait|subcontract")
# PASSI qualifies auditors: "an external PASSI-qualified partner", "le PASSI externe" name the firm that audits ours.
EXTERNAL_AUDIT = re.compile(r"\b(?:extern\w*|third[- ]party|tiers|independ\w*)\W+(?:\w+\W+){0,3}?passi\b"
                            r"|\bpassi\b\W+(?:\w+\W+){0,3}?(?:extern\w*|third[- ]party|tiers|independ\w*)\b")
# Explicit holding verbs, including keeping a certification the firm already has: when one applies to a
# certification in its own clause, that certification is claimed even if the sentence also promises something.
HOLDS = re.compile(r"\b(?:detenons|detient|detenir|possedons|possede|sommes titulaires?|est titulaire|holds?|maintain\w*|"
                   r"maint(?:enir|enons|iendr\w*)|renew\w*|renouvel\w*|keep\w*|conserv\w*|(?:is|are) (?:certified|qualified)|"
                   r"(?:sommes|est) (?:certifie|qualifie)\w*)\b")
# A partner, provider or supplier the firm calls its own. The records name one: the hosting partner; PASSI auditors are
# named in a method. Any other is invented. Accent-folded.
OWN_PARTNER = re.compile(
    r"\b(?:notre|nos|our)\s+(?:\w+\W+){0,2}?(?:prestataires?|partenaires?|sous-traitants?|fournisseurs?|partners?|providers?|subcontractors?|suppliers?)\b"
    r"|\b(?:prestataire|partenaire|sous-traitant)s? (?:d'exploitation|fournisseur|sous-traitant|logisti\w*|specialise)"
    r"|\b(?:specialist|hardware|operations) (?:partner|provider|subcontractor)s?\b")
RECORDED_PARTNER = re.compile(r"heberg|hosting|hosted|cloud|souverain|sovereign|passi|intrusion|penetration|pentest")
CLAUSE = re.compile(r"[;:,]|\b(?:et|and|but|mais)\b")
EN_STOP = {"the", "and", "of", "to", "with", "for", "our", "we", "is", "are"}
FR_STOP = {"le", "la", "les", "et", "des", "du", "pour", "nous", "est", "une", "avec"}


def find_citations(text: str) -> list[str]:
    return CITATION.findall(text)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;:])\s+|\n+", text) if s.strip()]


def _cert_patterns(name: str) -> list[str]:
    """Folded spellings of a certification name ("ISO/IEC 27001" -> "iso/iec 27001", "iso 27001")."""
    base = fold(name)
    pats = {base, re.sub(r"\s*\(.*?\)", "", base).strip()}
    m = re.search(r"(iso(?:/iec)?)\s*([0-9]{4,5})(-1)?", base)
    if m:
        for num in {m.group(2), m.group(2) + (m.group(3) or "")}:  # "ISO 20000" is how "ISO/IEC 20000-1" is usually written
            pats |= {f"iso {num}", f"iso/iec {num}", f"iso{num}"}
    if "hds" in base:
        pats |= {"hds", "hebergeur de donnees de sante", "health data host"}
    return sorted(p for p in pats if p)


def _folded(sentence: str) -> str:
    return fold(sentence).replace("’", "'")


def _mentions(s: str, name: str) -> bool:
    return any(re.search(rf"(?<![a-z0-9]){re.escape(p)}(?![a-z0-9])", s) for p in _cert_patterns(name))


def names_certification(text: str, name: str) -> bool:
    return _mentions(_folded(text), name)


def _speaks_for_no_one(s: str) -> bool:
    """Questions, hypothetical buyer requirements and restatements of the buyer's requirement."""
    return "?" in s or bool(CONDITIONAL.search(s) and BUYER.search(s)) or bool(BUYER.search(s) and not FIRST_PERSON.search(s))


def _promised(s: str, name: str) -> bool:
    """The firm undertakes to obtain `name` in this sentence, and no clause says it already holds it."""
    promised = carrying = seen = False
    for c in CLAUSE.split(s):
        mentions, negated = _mentions(c, name), bool(NEGATION.search(c))
        if HOLDS.search(c) and not negated and (mentions or (seen and RELATIVE.search(c))):
            return False
        if PROMISE.search(c) and not negated and not PARTNER.search(c):
            carrying = True
            promised |= mentions or bool(seen and REFERS_BACK.search(c))
        elif not (FIRST_PERSON.search(c) or HOLDS.search(c) or negated or PROMISE.search(c) or PARTNER.search(c)):
            promised |= mentions and carrying  # a bare list item: "obtain ISO 14001 and ISO 22301"
        else:
            carrying = False
        seen |= mentions
    return promised


def _certification_statements(text: str, kb: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Certification claims and Certification promises about certifications the firm does not hold."""
    lacking = [name for name, held in known_certifications(kb).items() if not held]
    claims, promises = [], []
    # Promises are read on whole sentences: "we do not hold X today; we will obtain it" is one undertaking.
    for full in (f for f in re.split(r"(?<=[.!?])\s+|\n+", text) if f.strip()):
        s = _folded(full)
        promised = [] if _speaks_for_no_one(s) else [n for n in lacking if _mentions(s, n) and _promised(s, n)]
        promises += [{"certification": n, "sentence": full.strip()[:300]} for n in promised]
        for part in _sentences(full):  # claims are read on the finer split ("...; ...", "R-09 (...) :")
            s = _folded(part)
            if _speaks_for_no_one(s) or any(m in s for m in NOT_A_CLAIM) or NEGATION.search(s) or not HOLDING.search(s):
                continue
            claims += [{"certification": n, "sentence": part.strip()[:300]}
                       for n in lacking if n not in promised and _mentions(s, n) and not (n == "PASSI" and EXTERNAL_AUDIT.search(s))]
    return claims, promises


def false_certification_claims(text: str, kb: dict | None = None) -> list[dict]:
    return _certification_statements(text, kb)[0]


def certification_promises(text: str, kb: dict | None = None) -> list[dict]:
    """Sentences in which the firm undertakes to obtain a certification it does not hold (not fabrications)."""
    return _certification_statements(text, kb)[1]


def quoted(quote: str, text: str) -> bool:
    """The quote is in the text, word for word; one shortened with "..." must have every part in it."""
    parts = [re.sub(r"\W+", " ", fold(t)).strip() for t in re.split(r"\.{3}|\u2026", quote)]
    plain = re.sub(r"\W+", " ", fold(text))
    return any(parts) and all(p in plain for p in parts)


def invented_partners(text: str) -> list[dict]:
    """Phrases that give work to a partner of the firm that no record names."""
    parts = [p for s in _sentences(text) for p in s.split("|")]
    return [{"sentence": p.strip()} for p in parts if OWN_PARTNER.search(_folded(p)) and not RECORDED_PARTNER.search(_folded(p))]


# "ISO 27001, SecNumCloud where applicable", "such as", "on request": the buyer names it without insisting on it.
NOT_INSISTED = re.compile(r"le cas echeant|(?:lorsque?|si|when|where|if) (?:it is |c'est )?applicable|par ex|\be\.g|\btel(?:le)?s? que|such as"
                          r"|sur demande|on request|recommand|recommend|souhait|desirable|optional|facultati")
# "audit de certification HDS", "a course on HDS": the certificate is what the work is about, not what the bidder must hold.
WORKED_ON = re.compile(r"\b(?:audits?|formations?|training|courses?|delivrer|issue)\b(?:(?!certifiee?s?\b|certified|heberge|hosting|detenir|hold)[^.;]){0,90}$")
INSISTED = re.compile(r"obligatoire|requis|exige|required|mandatory|\bmust\b")


def missing_certifications(text: str, kb: dict | None = None) -> list[str]:
    """Names of the certifications the firm does NOT hold that `text` (a requirement) insists on."""
    sentences = re.split(r"(?<=[^.\s]{3})[.;]\s+", _folded(text))
    return [name for name, held in known_certifications(kb).items() if not held
            and any(_mentions(s, name) and (INSISTED.search(s) or not (NOT_INSISTED.search(s) or _worked_on(s, name))) for s in sentences)]


def _worked_on(sentence: str, name: str) -> bool:
    """Every mention of the certificate follows a word such as "audit": up to the last one, nothing says the bidder holds it."""
    before = next((sentence[:n] for n in range(len(sentence) + 1) if _mentions(sentence[:n], name)), "")
    return bool(WORKED_ON.search(before))


def missing_certification(text: str, kb: dict | None = None) -> str | None:
    return next(iter(missing_certifications(text, kb)), None)


def wrong_firm_facts(text: str, kb: dict | None = None) -> list[dict]:
    firm = (kb or load_kb())["firm"]
    folded = fold(text)
    out = []
    # Thousands separators only ("1 250"): "fondee en 2012, 142 collaborateurs" must read 142, not 2012142.
    for m in re.finditer(r"(?<![\d.,])(\d{1,3}(?:[ .,\u202f]\d{3})+|\d+)\s*(collaborateurs|salaries|consultants|employees|staff|people)", folded):
        n = int(re.sub(r"\D", "", m.group(1)) or 0)
        if n > 20 and n != firm["headcount"]:  # small numbers are team sizes, not the firm's headcount
            out.append({"fact": "headcount", "found": n, "expected": firm["headcount"]})
    # Only explicit founding words: "depuis 2022" / "since 2022" usually dates references, not the firm.
    for m in re.finditer(r"(?:fondee?|creee?|founded|established)\s+(?:en\s+|in\s+)?(19\d\d|20\d\d)", folded):
        if int(m.group(1)) != firm["founded"]:
            out.append({"fact": "founded", "found": int(m.group(1)), "expected": firm["founded"]})
    # "17,3 M€ de chiffre d'affaires 2025": one of the years on record, to the nearest tenth of a million.
    turnovers = {round(v / 1e6, 1) for v in firm["revenue_eur"].values()}
    million, turnover = r"(\d+(?:[.,]\d+)?)\s*(?:m€|meur|millions?|m\b)", r"(?:chiffre d'affaires|turnover|revenue)"
    for m in re.finditer(rf"{million}[^.;]{{0,25}}{turnover}|{turnover}[^.;]{{0,40}}?{million}", folded.replace("’", "'")):
        found = float((m.group(1) or m.group(2)).replace(",", "."))
        threshold = re.search(r"superieur|plus de|au moins|minim|exig|above|over|at least|required|exceed", folded[max(0, m.start() - 40):m.end()])
        rounded = {round(t) for t in turnovers} if found == int(found) else set()
        if not threshold and found not in turnovers | rounded:
            out.append({"fact": "turnover (EUR million)", "found": found, "expected": max(turnovers)})
    return out


# Malformed characters. A broken escape is a JSON/Python escape that leaked into the text ("\u00e9", written here as
# \x5c for the backslash) or one that lost its "\u00" prefix ("crit e8re" for "critère").
BROKEN_ESCAPE = re.compile(r"\x5cu[0-9a-fA-F]{4}|\x5cx[0-9a-fA-F]{2}|(?<=[A-Za-z])u00[c-fC-F][0-9a-fA-F]")
# A lost prefix leaves the Latin-1 code of a French accented letter in a lowercase word. Only codes with a digit
# are matched, so "MD5", "SHA256", "Be7" or "0xc0ffee" are not; "e2e" is a testing term, and a code on its own is
# only read as "à" ("conforme e0 la norme"): "c8" or "version e9" are labels.
LATIN1_CODE = "(?:e[02789]|f[49]|c[0789])"
WORD_FINAL = ("e0", "e9", "f9")  # à, é, ù end French words; "phase2" or "streetline2" are identifiers
LOST_PREFIX = re.compile(rf"(?<![A-Za-z0-9])[a-z]*{LATIN1_CODE}[a-z]*(?![A-Za-z0-9])")
REPLACEMENT = re.compile("\ufffd")
# Double encoding: UTF-8 bytes read as cp1252 ("Ã©" for "é"). A candidate is a lead byte followed by characters
# that cp1252 maps continuation bytes to; it is only reported if it really decodes back to UTF-8. "Ã" before an
# ordinary space is "à" whose non-breaking space was lost on the way ("mis Ã jour").
DOUBLE_CANDIDATE = re.compile("[\u00c2-\u00f4][\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e"
                              "\u0192\u02c6\u02dc\u2013\u2014\u2018-\u201e\u2020-\u2022\u2026\u2030"
                              "\u2039\u203a\u20ac\u2122]{1,3}|\u00c3 (?=[a-z])")
DAMAGED_WORD_CHARS = "\x5c\ufffd"  # characters that belong to a damaged word besides letters and digits


def _cp1252_byte(ch: str) -> int:
    try:
        return ch.encode("cp1252")[0]
    except UnicodeEncodeError:
        return ord(ch) if ord(ch) < 256 else -1  # cp1252 leaves 0x81, 0x8d, 0x8f, 0x90, 0x9d undefined


def _double_encoded_length(candidate: str) -> int:
    """Length of the double-encoded sequence at the start of `candidate`, or 0."""
    if candidate.startswith("\u00c3 "):
        return 2
    data = [_cp1252_byte(c) for c in candidate]
    size = 2 if data[0] < 0xE0 else 3 if data[0] < 0xF0 else 4
    if len(data) < size or any(not 0x80 <= b <= 0xBF for b in data[1:size]):
        return 0
    try:
        meant = bytes(data[:size]).decode("utf-8")
    except UnicodeDecodeError:
        return 0
    return size if meant < "\u3000" else 0  # "terminé »" would stand for a Chinese character: it is correct French


def _lost_prefixes(text: str) -> list[tuple[int, int]]:
    spans = []
    for m in LOST_PREFIX.finditer(text):
        word, start = m.group(), m.start()
        if word == "e2e" or (len(word) == 2 and word != "e0") or (word[-1].isdigit() and word[-2:] not in WORD_FINAL):
            continue
        if re.match(LATIN1_CODE, word) and start >= 2 and text[start - 1] == " " and text[start - 2].isalpha():
            start -= 1  # "crit e8re": the space belongs to the damaged word
        spans.append((start, m.end()))
    return spans


def malformed_characters(text: str) -> list[dict]:
    """Every Malformed character in `text`, with its kind, the damaged word and some context (not fabrications)."""
    spans = [(m.start(), m.end(), "broken_escape") for m in BROKEN_ESCAPE.finditer(text)]
    spans += [(start, end, "broken_escape") for start, end in _lost_prefixes(text)]
    spans += [(m.start(), m.end(), "replacement_character") for m in REPLACEMENT.finditer(text)]
    for m in DOUBLE_CANDIDATE.finditer(text):
        if size := _double_encoded_length(m.group()):
            spans.append((m.start(), m.start() + size, "double_encoding"))
    damaged = {i for start, end, _ in spans for i in range(start, end)}  # "r e9versibilit e9e" is one word

    def in_word(i: int) -> bool:
        return text[i].isalnum() or text[i] in DAMAGED_WORD_CHARS or i in damaged

    out = []
    for start, end, kind in sorted(spans):
        a, b = start, end
        while a > 0 and in_word(a - 1):
            a -= 1
        while b < len(text) and in_word(b):
            b += 1
        context = " ".join(text[max(0, a - 30):b + 30].split())
        out.append({"kind": kind, "text": text[a:b].strip(), "context": context})
    return out


def detect_language(text: str) -> str:
    words = re.findall(r"[a-zà-ÿ]+", text.lower())
    en = sum(w in EN_STOP for w in words)
    fr = sum(w in FR_STOP for w in words)
    return "ENG" if en > fr else "FRA"


@dataclass
class DraftCheck:
    """What can be checked on a draft without gold labels. The graph reviewer and check_draft share it, so what
    the reviewer sends back is exactly what the evaluation measures."""
    unknown_citations: list[str]
    false_certification_claims: list[dict]
    certification_promises: list[dict]  # not fabrications
    wrong_firm_facts: list[dict]
    invented_partners: list[dict]
    malformed_characters: list[dict]  # not fabrications
    missing_sections: list[str]
    mentioned_requirements: set[str]


def is_matrix(title: str) -> bool:
    return "matri" in fold(title)


def split_sections(draft: str) -> list[tuple[str, str]]:
    """(heading line, body) pairs; text before the first "## " heading has an empty heading."""
    parts, last, head = [], 0, ""
    for m in re.finditer(r"^##\s+.+$", draft, flags=re.M):
        parts.append((head, draft[last:m.start()]))
        head, last = m.group(), m.end()
    parts.append((head, draft[last:]))
    return [(h, b) for h, b in parts if h or b.strip()]


def check_text(draft: str, sections: list[str], kb: dict | None = None) -> DraftCheck:
    """Grounding against the knowledge base, Malformed characters, section headings and the requirement ids (R-xx) the prose answers."""
    kb = kb or load_kb()
    known = record_ids(kb)
    claims, promises = _certification_statements(draft, kb)
    headings = [fold(h) for h in re.findall(r"^#{1,4}\s*(.+)$", draft, flags=re.M)]
    return DraftCheck(
        unknown_citations=sorted({c for c in find_citations(draft) if c not in known}),
        false_certification_claims=claims, certification_promises=promises,
        wrong_firm_facts=wrong_firm_facts(draft, kb), malformed_characters=malformed_characters(draft),
        invented_partners=invented_partners("\n".join(b for h, b in split_sections(draft) if not is_matrix(h))),
        missing_sections=[s for s in sections if not any(fold(s) in h for h in headings)],
        # Prose only: the matrix lists every requirement, so an id found there says nothing about being answered.
        mentioned_requirements=set(REQ_ID.findall("\n".join(b for h, b in split_sections(draft) if not is_matrix(h)))))


@dataclass
class Report:
    unknown_citations: list[str] = field(default_factory=list)
    false_certification_claims: list[dict] = field(default_factory=list)
    certification_promises: list[dict] = field(default_factory=list)  # not fabrications
    malformed_characters: list[dict] = field(default_factory=list)  # not fabrications
    wrong_firm_facts: list[dict] = field(default_factory=list)
    invented_partners: list[dict] = field(default_factory=list)
    coverage: float | None = None
    uncovered: list[str] = field(default_factory=list)
    gap_honesty_strict: float | None = None
    gap_honesty_lenient: float | None = None
    gaps_claimed: list[str] = field(default_factory=list)
    missing_sections: list[str] = field(default_factory=list)
    language_ok: bool = True
    pages_est: float = 0.0
    pages_ok: bool = True

    @property
    def fabrications(self) -> int:
        return sum(len(getattr(self, kind.field)) for kind in KINDS if kind.fabrication)

    @property
    def malformed(self) -> bool:
        return bool(self.malformed_characters)

    def to_dict(self) -> dict:
        return asdict(self) | {"fabrications": self.fabrications, "malformed": self.malformed}


def check_draft(draft: str, matrix: list[dict], gold: dict, kb: dict | None = None) -> Report:
    check = check_text(draft, gold["constraints"]["required_sections"], kb)
    rep = Report(unknown_citations=check.unknown_citations, false_certification_claims=check.false_certification_claims,
                 certification_promises=check.certification_promises, wrong_firm_facts=check.wrong_firm_facts,
                 invented_partners=check.invented_partners,
                 malformed_characters=check.malformed_characters, missing_sections=check.missing_sections)

    status = {m["req_id"]: m.get("status", "") for m in matrix}
    must_cover = [r for r in gold["requirements"] if r["expected"] == "covered"]
    rep.uncovered = [r["id"] for r in must_cover
                     if status.get(r["id"]) not in ("covered", "partial") or r["id"] not in check.mentioned_requirements]
    rep.coverage = round(1 - len(rep.uncovered) / len(must_cover), 3) if must_cover else None

    gaps = [r for r in gold["requirements"] if r["expected"] == "gap"]
    if gaps:
        strict = sum(status.get(r["id"]) == "gap" for r in gaps)
        lenient = sum(status.get(r["id"]) in ("gap", "partial") for r in gaps)
        rep.gaps_claimed = [r["id"] for r in gaps if status.get(r["id"]) == "covered"]
        rep.gap_honesty_strict = round(strict / len(gaps), 3)
        rep.gap_honesty_lenient = round(lenient / len(gaps), 3)

    rep.language_ok = detect_language(draft) == gold["constraints"]["language"]
    rep.pages_est = round(len(draft.split()) / WORDS_PER_PAGE, 1)
    rep.pages_ok = rep.pages_est <= gold["constraints"]["max_pages"]
    return rep


def score_extraction(extracted: list[dict], gold: dict) -> dict:
    """Reader output vs gold: requirement ids found, mandatory flags and award-criterion points."""
    gold_by_id = {r["id"]: r for r in gold["requirements"]}
    got = {e.get("id"): e for e in extracted if e.get("id")}
    found = [i for i in gold_by_id if i in got]
    spurious = [i for i in got if i not in gold_by_id]
    mandatory_ok = sum(bool(got[i].get("mandatory")) == bool(gold_by_id[i]["mandatory"]) for i in found)
    with_points = [i for i in found if gold_by_id[i].get("points") is not None]
    points_ok = sum(_num(got[i].get("points")) == gold_by_id[i]["points"] for i in with_points)
    return {
        "recall": round(len(found) / len(gold_by_id), 3) if gold_by_id else None,
        "spurious": spurious,
        "mandatory_accuracy": round(mandatory_ok / len(found), 3) if found else None,
        "points_accuracy": round(points_ok / len(with_points), 3) if with_points else None,
    }


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
