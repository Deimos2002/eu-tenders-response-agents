"""The buyer's version of a draft, and the deterministic checks it must pass before it can leave the firm.

The writer's draft is the internal review view: it cites knowledge-base records ([REF-007]), tags the requirements
it answers ([R-04]) and lists every requirement's status in the compliance matrix, because the grounding checks
and the reviewer need all of that. The buyer sees none of it. buyer_text() renders the buyer's version: ids
removed, lines about blocked requirements dropped, and the matrix replaced by a table of where each requirement
is answered. leaks(), admissions() and french_issues() check what is left. No LLM involved.
"""
from __future__ import annotations

import re
import unicodedata

from tw.kb import fold, get_record, in_language
from tw.verify import CITATION, FIRST_PERSON, NEGATION, REQ_ID, is_matrix, split_sections

ID = r"(?:R-\d{2}|REF-\d{3}|CV-\d{2}|CERT-[A-Z0-9]+|NOCERT-[A-Z0-9]+|MET-\d{3}|PART-\d{2}|FIRM)"
IDS = rf"{ID}(?:\s*(?:,|;|/|–|-|\bet\b|\band\b|\bà\b|\bto\b)?\s*{ID})*"
BRACKETED = re.compile(rf"\s*\[\s*{IDS}\s*\](?:\s*,?\s*\[\s*{IDS}\s*\])*")
# A pointer to records and nothing else: "(REF-003)", "(voir CV-01)", "(liste jointe en CV-08 à CV-12)".
PARENTHESISED = re.compile(rf"\s*\(\s*(?:(?:\w+\s+){{0,3}}(?:voir|see|cf\.?|preuves?|evidence|en|in)\s*:?\s*)?{IDS}\s*\)")
# "Addressing R-07." / "Addressing R-04 and R-08." / "Réponse à R-03." at the start of a line.
ADDRESSING = re.compile(rf"^(\s*(?:[-*]\s+)?)(?:addressing|en réponse à|réponse à|concernant)\s+{IDS}\s*[.:]\s*", re.I | re.M)
INTERNAL_WORD = re.compile(r"(?<=[:|(\[])\s*gaps?\b|\b(?:is|as|a) gap\b|bid_plan|\bbid plan\b|\bhouse standards?\b|\{\{|\bevidence set\b|\b(?:our|the) records\b(?! of)"
                           r"|\bstaffing plan\b|\bplan de l'offre\b|\bnotre standard\b|(?-i:\bMET\b)(?!-)|\bplan d'opérations\b|\boperations plan\b", re.I)


def drop_id_headings(text: str) -> str:
    """Headings without requirement ids; one that held nothing else goes."""
    return re.sub(r"(?m)^#+ *(?:[-–—:. ]*\n|$)", "", re.sub(r"(?m)^(#+(?: .*?)?)\s*\[?\bR-\d{2}\b\]?(?:\s*[:—–-])?[ \t]*", r"\1 ", text))


def paragraphs(draft: str) -> list[str]:
    """The paragraphs of the draft, outside the matrix that code writes."""
    prose = "".join(h + b for h, b in split_sections(draft) if not is_matrix(h))
    return [p for p in re.split(r"\n\s*\n", prose.strip()) if p.strip()]


TABLE_RULE = re.compile(r"(?m)^\|(?:\s*:?-+:?\s*\|)+\s*$")


def unnumbered(text: str) -> str:
    """A corrected paragraph without the "[11]" it was shown with, which the model sometimes copies."""
    return re.sub(r"^\s*\[\d+\]\s*", "", text)


def correct(draft: str, corrections: list[dict]) -> str:
    """`draft` with the paragraphs whose number a correction gives replaced. Asked for whole sections, the writer sent
    summaries of them back: the drafts lost up to 60% of their text. Headings stay, whatever the correction holds."""
    parts = paragraphs(draft)
    for c in corrections:
        n, text = c.get("number"), c.get("text")
        if type(n) is not int or not 1 <= n <= len(parts) or not isinstance(text, str):
            continue
        heads = re.match(r"(?:#+ .*(?:\n|$))*", parts[n - 1]).group().splitlines()
        kept = []
        for line in drop_id_headings(unnumbered(text)).splitlines():
            if line.startswith("#"):
                if is_matrix(line):
                    break
                if fold(line.lstrip("# ")) in {fold(h.lstrip("# ")) for h in heads}:
                    continue
                line = "### " + line.lstrip("# ")
            kept.append(line)
        body = "\n".join(kept).strip()
        if (rule := TABLE_RULE.search(parts[n - 1])) and body:  # a table keeps its columns, or the correction is refused
            body = TABLE_RULE.sub(rule.group(), body)
            if {len(re.findall(r"(?<!\\)\|", row)) for row in body.splitlines() if row.startswith("|")} - {rule.group().count("|")}:
                continue
        if body and (lost := sorted(set(REQ_ID.findall(parts[n - 1])) - set(REQ_ID.findall(body)))):
            body += f" [{', '.join(lost)}]"  # the wording changed, not what the paragraph answers
        parts[n - 1] = "\n".join([*heads, body]).strip()
    return "\n\n".join(p for p in parts if p) + "\n"


STATUS_FR = {"covered": "couvert", "partial": "partiel", "gap": "non couvert", "out_of_scope": "hors périmètre",
             "open": "à compléter", "unclear": "à préciser"}


def with_matrix(draft: str, title: str, evidence: list[dict], language: str) -> str:
    """`draft` with its compliance matrix written from the evidence records, replacing any the writer wrote."""
    prose = "".join(h + b for h, b in split_sections(draft) if not is_matrix(h)).rstrip()
    rows = [f"- {e['req_id']}: {STATUS_FR.get(e['status'], e['status']) if language == 'FRA' else e['status']}"
            + (f" [{', '.join(e['evidence_ids'])}]" if e["evidence_ids"] else "") for e in evidence]
    return f"{prose}\n\n## {title}\n" + "\n".join(rows) + "\n"


def rescue_text(draft: str) -> str:
    """`draft` with whatever a person typed after the last row of the compliance matrix moved above the matrix: the
    matrix is rewritten for the buyer, so text left under it would silently disappear."""
    out = ""
    for head, body in split_sections(draft):
        rows = list(re.finditer(r"^\s*[-*|]\W*R-\d+.*$", body, re.M)) if is_matrix(head) else []
        if rows and (typed := body[rows[-1].end():].strip()):
            out, body = f"{out.rstrip()}\n\n{typed}\n\n", body[:rows[-1].end()] + "\n"
        out += head + body
    return out


def requirement_lines(draft: str, req_id: str) -> str:
    """The paragraphs of the draft that answer `req_id` (a tag on a paragraph's first line covers the list or the
    table after it, a tag alone on its line the section it is in), outside the compliance matrix."""
    return "\n\n".join(block if _strip_ids(block).strip() else body for head, body in split_sections(draft) if not is_matrix(head)
                       for block in re.split(r"\n\s*\n(?!\|)", body) if req_id in REQ_ID.findall(block))


RECORD = r"(?:REF-\d{3}|CV-\d{2}|CERT-[A-Z0-9]+|MET-\d{3}|PART-\d{2})"
RECORDS = rf"{RECORD}(?:\s*(?:,|;|/|\bet\b|\band\b)?\s*{RECORD})*"
# A pointer worded into a sentence that is whole without it: "selon MET-016", "décrites dans MET-010 et MET-011". Any
# other bare id may be what the sentence speaks of ("cette séquence suit MET-012 et ..."): the writer rewords it.
POINTER = (r"\s*\b(?:as |comme |tels? que |telles? que )?(?:selon|suivant|conformément à|per|under|see|voir"
           r"|(?:décrit|prévu|défini|détaillé|described|defined|set out)\w*\s+(?:dans|par|in|by|under))\s+"
           rf"({RECORDS})(?!\s*(?:et|and)\b)")


def _begin(word: str, m: re.Match) -> str:
    """`word` in the place of an id, with a capital where the id opens a sentence, a list item or a title."""
    return word[0].upper() + word[1:] if re.search(r"(?m:^)[\s*\-\d.)|]*\Z|[.!?]\s+\Z", m.string[:m.start()]) else word


def bracket_ids(draft: str) -> str:
    """Ids the writer left bare, in parentheses or after the last cell of a table row, put back in square brackets
    inside the row: the one form that is always removed from the buyer's version."""
    def outside(pattern: str, new, text: str) -> str:
        parts = re.split(r"(\[[^\]]*\])", text)
        return "".join(p if i % 2 else re.sub(pattern, new, p, flags=re.I) for i, p in enumerate(parts))

    def person(m: re.Match) -> str:
        """A bare CV id stands for its person."""
        cv = get_record(m.group(1))
        name = cv["name"].replace("(fictional)", "").strip() if cv else ""
        return f"[{m.group(1)}]" if not name or name in m.string[:m.start()][-80:] else f"{name} [{m.group(1)}]"

    def ids_only(m: re.Match) -> str:
        """"[MET-012, phases]" keeps its id, "[stake: ...]" goes; any other bracket is a blank left to fill: leaks() names it."""
        if ids := re.findall(rf"\b{ID}\b", m.group(1)):
            return f"[{', '.join(ids)}]"
        return "" if re.match(r"\s*(?:stakes?|phases?|risks?|teams?|meetings?|deliverables?|service_levels?|indicators?|references?|operations?|scope"
                              r"|context|blockers?|records?|evidence|buyer|requirements?)\b", m.group(1), re.I) else m.group()

    def line(text: str) -> str:
        # "CV-02 (Karim Delaunoy)", "REF-001 (conseil régional, 2023) :": the words stay, the id goes behind them
        text = outside(r"\b((?:REF-\d{3}|CV-\d{2}))\s*\((?!\s*(?:REF|CV|MET|CERT|R)-)([^()|]{4,90})\)",
                       lambda m: f"{_begin(m.group(2), m)} [{m.group(1)}]", text)
        text = re.sub(r"^\s*((?:REF|MET)-\d{3}(?:\s*[,;]\s*(?:REF|MET)-\d{3})*)\s*$", r"[\1]", text)  # a CV id alone in a cell is a person
        text = re.sub(r"\[\s*bid_plan\s*:[^\[\]]*\]", lambda m: f"[{', '.join(ids)}]" if (ids := re.findall(rf"\b{ID}\b", m.group())) else "", text)
        text = re.sub(r"bid_plan(?:[.\s]\w+)?\[\d+\]|bid_plan\.\w+", "bid_plan", text)  # "[bid_plan.operations[0]]"
        text = re.sub(r"(?<=[\[(])\s*bid_plan[^\]),;]{0,30}[,;]?\s*|\s*[,;]\s*bid_plan[^\]),;]{0,30}(?=[\]),;])", "", text)
        text = re.sub(r"\s*(?:\[\s*\]|\(\s*\))", "", text)
        text = re.sub(r"\[([^\[\]]*)\](?!\()", ids_only, text)
        text = re.sub(rf"(?i)^\W*(?:références? aux exigences|exigences?(?: couvertes?| traitées?)?|requirements?(?: covered| addressed| answered)?)\W+({IDS})\W*$",
                      r"[\1]", text)
        # "Ces dispositions répondent à R-04 et R-09.": a sentence that only says which requirement it answers is a tag
        text = outside(r"(?<=[.;!?] )[^.;|]{0,60}\b(?:répond|respond|couvr|satisf|address|answer|cover|meet)\w* (?:\w+(?:ment|ly) )?(?:aux? |à |to |the )?(?:exigences? |requirements? )?"
                       rf"({IDS})\.", r"[\1]", text)
        text = outside(rf"\(({RECORDS})\)", r"[\1]", text)
        text = outside(rf"\s*[,;]\s*({RECORDS})\s*\)", r" [\1])", text)
        text = outside(rf"\(({RECORDS})\s*[,;:]\s*", r"[\1] (", text)
        text = outside(POINTER, r" [\1]", text)
        # "the plan in MET-012", "the MET-014 register", "notre méthode MET-012", "... to meet R-09"
        text = outside(rf"(?<=[a-zà-ÿ]) (?:in|dans) ({RECORDS})(?=[.,;)]|$)", r" [\1]", text)
        text = outside(r"(?<=\b(?:the|our) )(MET-\d{3}) (?=[a-z])", r"[\1] ", text)
        text = outside(r"\b(méthode|procédure|method|procedure|process|processus|standard|plan) (MET-\d{3})", r"\1 [\2]", text)
        text = outside(rf",? (?:to (?:meet|address|satisfy|answer|cover)|(?:afin de|pour) (?:répondre à|satisfaire|couvrir|respecter)) ({IDS})", r" [\1]", text)
        text = outside(rf"\s*[—–]?\s*({RECORDS})(?=\s*:)", r" [\1]", text)
        text = outside(rf"(?<=[.;|])\s*({IDS})(?=\s*(?:\||—|–|[.;]?\s*$))", r" [\1]", text)
        text = outside(r"(?<![\w-])(CV-\d{2})(?!\d)", person, text)
        if m := re.match(r"^(\s*\|.*)\|\s*((?:\[[^\]|]*\][\s.,]*)+)\|?\s*$", text):  # "| ... | [MET-001]"
            text = f"{m.group(1).rstrip()} {m.group(2).strip()} |"
        return text.rstrip() + " |" if text.startswith("|") and not text.rstrip().endswith("|") else text
    return "\n".join(line(t) if not t.lstrip().startswith("#") else t for t in draft.replace("\u2011", "-").split("\n"))


def plain_words(text: str, language: str) -> str:
    """The firm's internal words as a buyer understands them; a reference named by its id, by its client."""
    fr = language == "FRA"

    def reference(m: re.Match) -> str:
        ref = in_language(m.group(1), language)
        if not ref:
            return m.group()
        named = f"notre référence « {ref['client_type']} » ({ref['year']})" if fr else f"our reference “{ref['client_type']}” ({ref['year']})"
        return f"{_begin(named, m)} [{m.group(1)}]"

    parts = re.split(r"(\[[^\]]*\])", text)
    text = "".join(p if i % 2 else re.sub(r"(?:\b(?:la|notre|the|our) )?(?:\b(?:référence|mission|reference|project) )?\b(REF-\d{3})\b", reference, p, flags=re.I)
                   for i, p in enumerate(parts))
    plan = r"(?:bid[_ ]plan|staffing plan|operations plan|plan d['’]opérations|plan de l['’]offre)\b"
    if fr:
        text = re.sub(r"\s*\([^()|]*\bdu standard\)", "", re.sub(r"\bnotre standard\b", "notre pratique habituelle", text))
        text = re.sub(rf"(?i)\b(conform\w+) au {plan}", r"\1 à notre proposition", text)
        text = re.sub(rf"(?i)\bdu {plan}", "de notre proposition", re.sub(rf"(?i)\bau {plan}", "dans notre proposition", text))
        text = re.sub(rf"(?i)\b(?:(?:le|un|notre|ce) )?{plan}", lambda m: _like("notre proposition", m.group()), text)
        # The reader has the proposal in hand: "prévu dans notre proposition" points nowhere
        return re.sub(r"(?<! et),? (?:conform\w+ à|selon|(?:tel que |comme )?(?:décri|prév|défin|précis)\w+ dans) notre proposition(?=[.,;)]|$)", "", text, flags=re.M)
    text = re.sub(r"(?i)\bhouse-standard\b", "usual", text)
    text = re.sub(r"(?i)\b(?:(?:our|the|a) )?house standards?\b", lambda m: _like("our usual practice", m.group()), text)
    parts = r"(?=(?:meetings?|deliverables?|risks?|team|phases?|schedule|timeline|indicators?|assignments?|service[- ]levels?|references?|tables?)\b)"
    text = re.sub(rf"(?i)\b(?:(?:our|the|this) )?{plan} {parts}", lambda m: _like("the ", m.group()), text)
    text = re.sub(rf"(?i)\b(?:(?:our|the|this) )?{plan}", lambda m: _like("this proposal", m.group()), text)
    return re.sub(r"(?<! and),? (?:as (?:described|set out|defined|stated) in|as per|according to|in line with) this proposal(?=[.,;)]|$)", "", text, flags=re.M)


def clean(draft: str, language: str, buyer_wording: str = "") -> str:
    """Every correction with one right answer, made by code: the writer is only asked for the others."""
    draft = re.sub("[\u00ad\u200b-\u200d\u2060\ufeff]", "", unicodedata.normalize("NFC", draft))  # soft hyphens, zero-width characters
    draft = re.sub(r"(?m)^\(([A-ZÀ-Ý][^()\n]{60,}[.!])\)", r"\1", draft)  # a paragraph is no aside
    draft = re.sub(r"(?m)(?<=[.!?])((?:\s*\[[^\]\n]*\])*)[,;][ \t]*$", r"\1", draft)  # "... signé. [MET-004],"
    # Bold opened on one side of a table and closed on the other: '**The table shows... \n\n| A |\n\n.** We decide'
    draft = "\n\n".join(p.replace("**", "") if p.count("**") == 1 else p for p in draft.split("\n\n"))
    draft = re.sub(r"(?m)^[.,;]\s+(?=\w)", "", draft)
    # The outline's own question, repeated above each answer
    draft = re.sub(r"(?mi)^\W*(?:comment nous procédons|how we (?:do it|proceed|carry it out))\s*:\W*(\w?)", lambda m: m.group(1).upper(), draft)
    draft = re.sub(r"(?i)\s*[—–-]\s*(?:comment nous procédons|how we (?:do it|proceed|carry it out))\s*(?=[:.*])", "", draft)
    # "Compte rendu mensuel de TMA (compte rendu mensuel)"
    draft = re.sub(r"([^|.;()\n]{4,140}?) \(([^()|\n]{4,90})\)", lambda m: m.group(1) if fold(m.group(2)) in fold(m.group(1)) else m.group(), draft)
    draft = numbered_steps(symbols(plain_words(bracket_ids(draft), language), language))
    draft = re.sub(r"[,;]((?:\s*\[[^\]\n]*\])+)(?=\s*[.;,])", r"\1", draft)  # "un plan d'action, [MET-014]."
    draft = bold_openings(point_up(no_repeats(draft)))
    return fix_french(draft, buyer_wording) if language == "FRA" else draft


def without_ids(text: str) -> str:
    """A table cell without ids, nor the words that led to one ("rapports d'audit et MET-005", "(MET-018 appliqué)")."""
    text = re.sub(r"\s*\([^()]*\b(?:R|REF|MET|CERT|PART)-[A-Z0-9]+[^()]*\)", "", text)
    lead = r"(?:as )?per|as (?:described|defined|set out|required) (?:in|by)|comme (?:décrit|défini|prévu) (?:dans|par|en)|et|and|avec|with|pour|for|to|selon|per|dans|in|de|of|voir|see|conforme(?:s|ment)? (?:à|au)|conformément à|according to|in line with"
    return re.sub(rf"\s*(?:\b(?:{lead})\s+)?{IDS}", "", _strip_ids(bracket_ids(text))).strip()


def once(section: str) -> str:
    """A section whose "### " parts appear once. A part written twice keeps its first version, unless the second answers
    something the first does not: then its text stays, without the heading."""
    parts: dict[str, str] = {}
    for part in re.split(r"(?m)^(?=### )", section):
        title = fold(part.split("\n", 1)[0]) if part.startswith("### ") else ""
        if title not in parts:
            parts[title] = part
        elif title and set(REQ_ID.findall(part)) - set(REQ_ID.findall(parts[title])):
            parts[title] = f"{parts[title].rstrip()}\n\n{part.partition(chr(10))[2].strip()}\n\n"
    return "".join(parts.values()).strip()


def no_repeats(draft: str) -> str:
    """A paragraph written twice, word for word, stays once, unless the second is tagged with another requirement."""
    seen: dict[str, set[str]] = {}
    out = []
    for p in re.split(r"\n\s*\n", draft):
        key, tags = fold(_strip_ids(p)), set(REQ_ID.findall(p))
        if len(key) > 80 and not p.startswith("#"):
            if key in seen and tags <= seen[key]:
                continue
            seen.setdefault(key, set()).update(tags)
        out.append(p)
    return "\n\n".join(out)


def point_up(draft: str) -> str:
    """"The table below" says "above" when the table comes before the paragraph and none comes after."""
    blocks = re.split(r"(\n\s*\n)", draft)
    for i in range(2, len(blocks), 2):
        if blocks[i - 2].lstrip().startswith("|") and not (i + 2 < len(blocks) and blocks[i + 2].lstrip().startswith("|")) \
                and not blocks[i].lstrip().startswith(("|", "#")):
            blocks[i] = re.sub(r"\b(table(?:au)?x?(?: \w+)?) ci-dessous\b", r"\1 ci-dessus", blocks[i])
            blocks[i] = re.sub(r"\b(tables?) below\b", r"\1 above", blocks[i])
    return "".join(blocks)


# "Accès et droits : seuls ...", "Maintenance corrective. L'équipe ...": a title, unless a sentence starts there.
OPENING = re.compile(r"^(?!(?:Nous|Notre|Nos|Les?|La|Une?|En|Dans|Pour|Si|Chaque|Ces?|Cette|Quorvelle|Voir|Parmi|See|Among|We|Our|The|An?|In|For|If|Each|Every|This|These)\b|L['’])"
                     r"([A-ZÀ-Ý][^.:|*\n]{3,90}?\s?[.:])(?= +\S| *\n$| *\n1\. )")


def bold_openings(draft: str) -> str:
    """Where three paragraphs or more of a part open on a title, all of them are in bold."""
    def part(text: str) -> str:
        blocks = re.split(r"(\n\s*\n|(?<=\n)(?<!\n\n)(?=[A-ZÀ-Ý*]))", text)
        if sum(bool(OPENING.match(b) or b.startswith("**")) for b in blocks) < 3:
            return text
        # "Title.\n" is followed by its paragraph: they become one, "**Title.** We ..."
        return "".join(re.sub(r"^(\*\*[^*]+\*\*) *\n$", r"\1 ", OPENING.sub(r"**\1**", b)) for b in blocks)
    return "".join(part(p) for p in re.split(r"(?m)^(?=#)", draft))


def bold_titles(text: str) -> str:
    """A paragraph's title left alone on its line becomes its bold opening, as asked; over a list it stays alone.
    A line of ids is no title."""
    text = re.sub(r"(?m)^(?![#|\-*\d\[({>]|.*\b(?:REF|CV|MET|CERT|R)-\d)([^\n|]{3,110}?[^\s.:;,!?|\]*])[ ]*\n\n?(?=1\. )", r"**\1**\n\n", text)
    return re.sub(r"(?m)^(?![#|\-*\d\[({>]|.*\b(?:REF|CV|MET|CERT|R)-\d)([^\n|]{3,110}?[^\s.:;,!?|\]*])[ ]*\n\n?(?=[^\s#|\-*\d\[({])", r"**\1.** ", text)


def numbered_steps(text: str) -> str:
    """Steps written on one line ("1. ... 2. ... 3. ...") as a list."""
    def split(line: str) -> str:
        for mark in (r"\.", r"\)"):
            numbers = [int(n) for n in re.findall(rf"(?:^|\s)(\d){mark}\s", line)]
            if len(numbers) >= 3 and numbers == list(range(1, len(numbers) + 1)):
                line = re.sub(rf"(?:^|\s+)(\d){mark}\s+", r"\n\1. ", line).strip()
                return re.sub(r"(?<!\n)\n1\. ", "\n\n1. ", line)
        return line
    return "\n".join(split(t) if not t.startswith("|") else t for t in text.split("\n"))


def symbols(text: str, language: str) -> str:
    """">= 95 %" in words, as a public buyer writes it; and no "R-xx", which stands for ids the buyer never sees."""
    least, most, needs = ("au moins", "au plus", "les exigences") if language == "FRA" else ("at least", "at most", "the requirements")
    text = re.sub(r"(?i)\b(to|of|for|against|with|à|pour) R-xx\b(?! [a-z])", rf"\1 {needs}", text)
    text = re.sub(r"(?i)\b(every|each|chaque|toute) R-xx\b(?! [a-z]*(?:requirement|exigence))", rf"\1 {needs.split()[-1].rstrip('s')}", text)
    text = re.sub(r"(?i) ?[(\[]R-xx[)\]]| ?\bR-xx\b", "", text)
    return re.sub(r"\s*(?:<=|≤)\s*(?=\d)", f" {most} ", re.sub(r"\s*(?:>=|≥)\s*(?=\d)", f" {least} ", text))


def answered_in(draft: str) -> dict[str, str]:
    """The section that says the most on each requirement: where the matrix sends the buyer. The plan assigns one
    section per requirement, but the writer sometimes answers it in another."""
    words: dict[str, dict[str, float]] = {}
    for head, body in split_sections(draft):
        if head and not is_matrix(head):
            title = head.lstrip("# ").strip()
            for block in re.split(r"\n\s*\n|\n(?=\s*(?:[-*|]|\d+[.)])\s)", body):
                tags = set(REQ_ID.findall(block))
                for r in tags:  # a line tagged with six requirements says little about each
                    at = words.setdefault(r, {})
                    at[title] = at.get(title, 0) + len(block.split()) / len(tags)
    return {r: max(at, key=at.__getitem__) for r, at in words.items()}


def typography(text: str) -> str:
    """French spacing: a non-breaking space before ":", ";", "!", "?", "%" and inside « »."""
    text = re.sub(r"[ \t\u00a0]*([;:!?])(?=\s|\*|$)", "\u00a0\\1", text, flags=re.M)
    text = re.sub(r"(?<=\d)[ \t]*%", "\u00a0%", text)
    return re.sub(r"«\s*", "«\u00a0", re.sub(r"\s*»", "\u00a0»", text))


def _strip_ids(line: str) -> str:
    line = ADDRESSING.sub(r"\1", line)
    line = BRACKETED.sub("", line)
    line = PARENTHESISED.sub("", line)
    line = re.sub(r"[ \t]+([.,;:])", r"\1", line)
    line = re.sub(r"^\s*:\s*|(?<=[;,(])\s*:(?=\s)", "", line)  # "REF-006 : pour un conseil ...": the id gone, its colon goes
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
        elif m.get("status") in ("covered", "partial", "open", "unclear") and m.get("section"):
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
    text = "\n".join(out).strip() + "\n"
    return typography(text) if language == "FRA" else text.replace(" ;", ";")  # the plan's tables space it the French way


def leaks(text: str) -> list[str]:
    """Internal identifiers and internal words in buyer text: anything here fails the draft."""
    found = set(re.findall(r"\[[^\[\]\n]{2,60}\](?!\()", text)) | set(CITATION.findall(text)) | set(REQ_ID.findall(text)) | {m.lower().strip() for m in INTERNAL_WORD.findall(text)}
    return sorted(found)


# A sentence admits a shortfall when it names one outright, or when it says for the firm that it does not hold a
# certification, a reference, a turnover or a requirement. Accent-folded.
# On its own, a risk or a defect the contract will treat; so is "en cas de non-conformité ..., nous ...".
NONCONFORMITY = re.compile(r"(?<!cas de )(?<!pour )(?<!cas d'une )(?<!lors d'une )(?<!si une )(?<!toute )(?<!chaque )(?<!any )(?<!each )(?<!every )(?<!case of )"
                           r"(?<!if a )\bnon[- ]conform\w*")
SHORTFALL = re.compile(r"(?<!tout )(?<!chaque )(?<!cas d')(?<!moindre )\becart\b|\b(?:lacune|gap|shortfall|ne repond pas|does not meet|do not meet)\b"
                       r"|\b(?:absence|faute) d\w* (?:certification|qualification|reference|accreditation)"
                       r"|\b(?:lacks?|lacking)\b|\bpas (?:encore )?(?:de )?certifi|\bnot (?:yet )?certified")
CAPABILITY = re.compile(r"certifi|accredit|qualifi|\biso\b|\bhds\b|secnumcloud|passi|reference|chiffre d'affaires|turnover|revenue"
                        r"|exigence|requirement")


def admissions(text: str) -> list[str]:
    """Sentences of buyer text that tell the buyer the firm does not meet something."""
    out = []
    for sentence in (s.strip() for s in re.split(r"(?<=[.!?;])\s+|\n+|\|", text) if s.strip()):
        s = fold(sentence).replace("’", "'")
        clauses = re.split(r"[,;:()]", s)  # "(not hosting)" limits a scope; it does not deny a capability
        denied = any(NEGATION.search(c) and CAPABILITY.search(c) for c in clauses)
        if SHORTFALL.search(s) or (NONCONFORMITY.search(s) and FIRST_PERSON.search(s)) or (denied and FIRST_PERSON.search(s)):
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
    "reversibility": "réversibilité", "consulting": "conseil", "service lead": "responsable de prestation",
    "cloud architect": "architecte cloud", "rollback": "retour arrière", "hotfix": "correctif", "patch": "correctif",
    "patches": "correctifs", "post-mortem": "analyse après incident", "go-live": "mise en production", "run": "exploitation",
    "build": "réalisation", "release": "version", "releases": "versions", "workflow": "circuit de traitement",
    "ticketing": "gestion des demandes", "sprint planning": "planification du sprint", "product owner": "responsable produit",
    "user stories": "besoins utilisateurs", "stories": "besoins utilisateurs", "sponsor": "commanditaire",
    "buyer": "le nom de l'acheteur", "workaround": "solution de contournement", "service desk": "centre de services", "reproduce": "reproduit",
    "stakeholder": "partie prenante", "stakeholders": "parties prenantes", "cut-over": "bascule", "pen test": "test d'intrusion",
    "pen tests": "tests d'intrusion", "timestamps": "horodatages", "quality": "qualité", "delivery": "livraison", "compliance": "conformité",
    "core team": "équipe permanente", "acceptance": "recette", "charter": "charte", "owner": "responsable", "runbook": "mode opératoire",
}
REGISTER = {"certif.": "« certification »"}


# The terms code can replace without the writer: same gender and no elision ("le backlog" -> "le carnet de produit").
# The others change the words around them ("le monitoring" -> "la supervision") and stay with the writer.
SAFE_TERMS = [("backlog", r"incident\s+backlog|backlog\s+(?:d['’]\s?)?incidents?", "stock d'incidents"),
              ("backlog", r"(?:product )?backlog(?=\s+(?:des?|du|d['’]))(?!\s+de produit)", "carnet"),
              ("backlog", r"(?:product )?backlog(?:\s+(?:de )?produit)?", "carnet de produit"),
              ("reporting", "reporting", "compte rendu"), ("deliverable", "deliverable", "livrable"),
              ("deliverables", "deliverables", "livrables"), ("dashboard", "dashboard", "tableau de bord"),
              ("rollback", "rollback", "retour arrière"), ("hotfix", "hotfix", "correctif"), ("patch", "patch", "correctif"),
              ("patches", "patches", "correctifs"), ("service lead", "service lead", "responsable de prestation"),
              ("cloud architect", "cloud architect", "architecte cloud"), ("sponsor", "sponsor", "commanditaire"),
              ("sprint planning", "sprint planning", "planification du sprint"), ("product owner", "product owner", "responsable produit"),
              ("service desk", "service desk", "centre de services"), ("pen tests", "pen tests", "tests d'intrusion"),
              ("pen test", "pen test", "test d'intrusion"), ("timestamps", "timestamps", "horodatages"),
              ("runbook", "runbook", "mode opératoire"), ("runbooks", "runbooks", "modes opératoires"), ("logs", "logs", "journaux"),
              ("changes", "changes", "changements"), ("deputy", "deputy", "suppléant"),
              ("guideline", "guideline", "recommandation"), ("guidelines", "guidelines", "recommandations"),
              ("full time", "full[- ]time", "à temps plein"), ("part time", "part[- ]time", "à temps partiel"),
              ("post-mortem", "post-?mortem", "retour d'expérience"), ("acceptance", "acceptance", "acceptation"),
              ("environnement d'acceptation", r"environnement d['’]acceptation", "environnement de recette"),
              ("mise en acceptation", "mise en acceptation", "mise en recette"),
              ("service request", "service request", "demande de service"), ("service requests", "service requests", "demandes de service"),
              *((f"closé{e}", f"closé{e}", f"clôturé{e}") for e in ("", "e", "s", "es")),
              ("remplacante", "remplacante", "remplaçante"), ("remplacant", "remplacant", "remplaçant"),
              # "député" is a member of parliament: the writer's false friend for "deputy"
              ("subcontracté", "subcontracté", "sous-traité"), ("subcontractée", "subcontractée", "sous-traitée"),
              *((en, en, ANGLICISMS[en]) for en in ("release", "releases", "roadmap", "workflow", "scope", "process", "manager", "skills",
                                                    "stakeholder", "stakeholders", "follow-up", "user stories", "stories", "meetings")),
              # Masculine nouns for these loan words: the article and the adjective around them stay right
              ("kick-off", r"réunion (?:de )?kick-?off|kick-?off meeting", "réunion de lancement"), ("kick-off", "kick-?off", "lancement"),
              ("monitoring", "monitoring", "suivi"), ("ticketing", "ticketing", "suivi des demandes"), ("handover", "handover", "transfert"),
              ("workaround", "workaround", "contournement"), ("go-live", "go-live", "passage en production"),
              ("cut-over", "cut-?over", "basculement"), ("staffing", "staffing", "dimensionnement"),
              ("député", "député", "suppléant"), ("députés", "députés", "suppléants")]


def _like(word: str, model: str) -> str:
    """`word` with the capitals of `model`."""
    return word.upper() if len(model) > 1 and model.isupper() else word[0].upper() + word[1:] if model[0].isupper() else word


def fix_french(text: str, buyer_wording: str = "") -> str:
    """The corrections of french_issues() that have one right answer, made without a model call."""
    def accent(m: re.Match) -> str:
        right = _ACCENTED.get(fold(m.group()))
        return _like(right, m.group()) if right and m.group().lower() != right else m.group()

    text = re.sub(r"[A-Za-zÀ-ÿ]+(?:-[A-Za-zÀ-ÿ]+)*", accent, text)
    # "réunion de lancement (kick-off)", "rapport de prise en charge (takeover report)": the French is there already
    text = re.sub(rf"(?i) \((?:(?:{'|'.join(t for t in ANGLICISMS if t not in buyer_wording.lower())})|(?:takeover|handover|exit)[ a-z-]*)\)", "", text)
    text = re.sub(r"(?i)\bn/a\b", "sans objet", text)
    for term, pattern, french in SAFE_TERMS:
        if not re.search(rf"(?<![\w-]){term}(?![\w-])", buyer_wording.lower()):
            text = re.sub(rf"(?<![\w-])(?:{pattern})(?![\w-])", lambda m, fr=french: _like(fr, m.group()), text, flags=re.I)
    # The name may need an article that code does not know ("la Métropole de Lyon"): this noun is always right.
    for before, after in ((r"le buyer", "l'acheteur"), (r"du buyer", "de l'acheteur"), (r"au buyer", "à l'acheteur"), (r"(?<![(\w-])buyer", "acheteur")):
        text = re.sub(rf"(?i)\b{before}\b", lambda m, fr=after: _like(fr, m.group()), text)
    return text


def french_issues(text: str, buyer_wording: str = "") -> list[str]:
    """Missing accents, English terms with a standard French equivalent, and abbreviations out of register. A term the
    buyer's own requirements use, or one glossed in parentheses after its French equivalent, is accepted."""
    out = []
    for word in dict.fromkeys(re.findall(r"[A-Za-zÀ-ÿ]+(?:-[A-Za-zÀ-ÿ]+)*", text)):
        right = _ACCENTED.get(fold(word))
        if right and word.lower() != right:
            out.append(f"« {word} » : écrire « {right} »")
    # Certification titles keep their English name ("ISO 27001 Lead Implementer"), and so do the roles of Scrum.
    low = re.sub(r"\blead (?:implementer|auditor)\b|\bproduct owner\b", "", text.lower())
    theirs = buyer_wording.lower()
    for term, french in ANGLICISMS.items():
        word = rf"(?<![\w-]){re.escape(term)}(?![\w-])"
        if re.search(word, theirs):
            continue
        if re.search(word, re.sub(rf"\(\s*{word}\s*\)", "", low)):
            out.append(f"« {term} » : écrire « {french} »")
    out += [f"« {sym} » : écrire {french}" for sym, french in REGISTER.items() if sym in low]
    return out
