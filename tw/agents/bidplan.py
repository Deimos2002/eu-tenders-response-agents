"""The bid plan: what every section of a response must agree on, fixed once as data and printed as tables by code.

Written in one go, a response gave the same incident two deadlines, listed the team twice and broke its own tables.
Here one call decides the stakes, people, dates, service levels, risks and indicators; the sections are then written
around the tables, which come out the same everywhere. Facts about people and references are taken from the
knowledge base, never from the model.
"""
from __future__ import annotations

import re

from tw.agents.contracts import object_list
from tw.buyer import ANGLICISMS, admissions, symbols, without_ids
from tw.kb import fold, get_record, in_language, record_ids, unavailable
from tw.verify import names_certification

SYSTEM = """You are the bid manager of Quorvelle Conseil (a fictional IT consulting firm). Before the proposal is written, you
fix what all its sections must agree on. Your rows are printed as tables that the buyer's evaluation committee reads.
- Write in the tender's language ("FRA": French, "ENG": English), in short, complete phrases that read well to a civil
  servant: no telegraphic notes, no "j/sem", no internal word ("house standard", "record", MET-xxx). For a French tender,
  translate every role and term of the English records; never write {terms}. For an English tender, no French word or acronym.
- First picture the service at work: what this buyer does, who depends on it, what happens on an ordinary day and in a
  peak, what breaks, who is hurt when it does. Use what you know of this kind of service to name the real operations,
  events and failure cases; never present as a fact about this buyer something the tender does not say.
- Everything is about THIS contract: use the buyer's own systems, services, users and constraints (context, scope), and
  cover every item of the scope that is not in "not_ours". A row that would fit any other tender is worth nothing. Never expand an acronym, or
  explain a term, that the tender does not explain itself.
- Facts about the firm come from the records only. Commitments are those of the "house standard" records, used where they
  fit this contract; the tender's own figures come first. Never promise more than the records do.
- What the firm does not do (FIRM, "does_not_do") is done by a partner only when FIRM lists that partner for that role under "partners", and the row
  says so. Never name or imply any other partner, provider, supplier or subcontractor: leave that work out.
- "not_ours" lists the work the firm cannot do: no operation, person, deliverable or commitment about it.
- Call the buyer by its name ("buyer"). People have the role of their record, or service lead; invent no title.
- References: read all of them and take first the one whose client and work are closest to this need.
- One figure for one thing: a deadline or a target is the same in every table.
- Dates are months from notification (M0), inside the contract's duration, and a buyer must find them credible: time to
  build, test, pilot and be accepted before anything new goes live; the handover is the last three months.
- Requirements in "blockers" are handled elsewhere: never mention them or anything the firm lacks.
Call submit_bid_plan once.""".replace("{terms}", ", ".join(f"{en} ({fr})" for en, fr in ANGLICISMS.items()))


def _rows(description: str, **columns: str) -> dict:
    return {"type": "array", "description": description, "items": {"type": "object", "required": list(columns), "properties": {
        k: {"type": "string", "description": v} for k, v in columns.items()}}}


TOOL = {"type": "function", "function": {"name": "submit_bid_plan", "description": "What every section must agree on.", "parameters": {
    "type": "object", "properties": {
        "operations": _rows("5 to 7 operations or parts of the service this contract is about (what the service does, or what we do on each "
                            "system), in the order of its life; not project management, not our internal methods", operation="Its name, for this buyer",
                            how="How it works or how we carry it out, step by step, in 2 or 3 sentences", failure="A case that goes wrong, and what we then do"),
        "stakes": _rows("4 to 6 stakes or constraints of this buyer", stake="What is at stake, on which system or service, for whom",
                        implication="What it demands of the contractor", response="What we do about it, concretely"),
        "team": _rows("Only the people this contract needs, 4 to 8; the first is the service lead asked for", cv_id="CV-xx",
                      role="Role in this contract", involvement="Share of time or days, and in which phases",
                      tasks="What they do on which system or service", deputy="CV-xx who replaces them (another person of the records)"),
        "meetings": _rows("3 or 4 meetings", name="", frequency="", attendees="Who attends, on each side", decides="What is decided there"),
        "phases": _rows("4 to 7 phases, first to last", period="M0 to M+x", name="", work="What is done, on which systems",
                        people="Roles of the team", closing="What closes the phase, and who signs"),
        "deliverables": _rows("6 to 9 deliverables", name="", date="Month, or frequency", owner="Role of the team", acceptance="How the buyer checks and accepts it"),
        "service_levels": _rows("One row per priority, only when the contract includes support, maintenance or running a service; else empty",
                                priority="Priority and what it means on this buyer's systems", response="Time to take it in charge",
                                workaround="Time to a workaround", fix="Time to the fix"),
        "risks": _rows("5 or 6 risks specific to this contract", risk="", consequence="", prevention="What we do, when", owner="Role of the team"),
        "indicators": _rows("5 to 7 indicators", indicator="", target="A figure of the records or of the tender, never one of your own; "
                            "else what must be true, without a figure (every release accepted before it goes live)", source="How and from what it is measured", frequency=""),
        "references": _rows("The 3 to 5 closest to this need, at least as many as asked, closest first; client, dates and results are printed "
                            "from the record", ref_id="REF-xxx", relevance="In one sentence, what we did there that will serve this contract; not the year, services or result, printed beside it"),
    }, "required": ["operations", "stakes", "team", "meetings", "phases", "deliverables", "service_levels", "risks", "indicators", "references"]}}}

# Column headings; the keys are the placeholders the section writer leaves in its text.
HEADINGS = {
    "FRA": {"stakes": ("Enjeu", "Ce qu'il implique", "Notre réponse"),
            "team": ("Nom", "Rôle dans le marché", "Expérience", "Implication", "Missions", "Suppléance"),
            "meetings": ("Instance", "Fréquence", "Participants", "Décisions"),
            "phases": ("Période", "Phase", "Travaux", "Intervenants", "Clôture"),
            "deliverables": ("Livrable", "Échéance", "Responsable", "Modalité d'acceptation"),
            "service_levels": ("Priorité", "Prise en charge", "Solution de contournement", "Correction"),
            "risks": ("Risque", "Conséquence", "Prévention", "Responsable"),
            "indicators": ("Indicateur", "Cible", "Mesure", "Fréquence"),
            "references": ("Client", "Année et durée", "Montant et équipe", "Prestations", "Résultat", "Apport pour ce marché")},
    "ENG": {"stakes": ("Stake", "What it implies", "Our response"),
            "team": ("Name", "Role in this contract", "Experience", "Involvement", "Tasks", "Deputy"),
            "meetings": ("Meeting", "Frequency", "Attendees", "Decisions"),
            "phases": ("Period", "Phase", "Work", "People", "Closed by"),
            "deliverables": ("Deliverable", "Due", "Responsible", "Acceptance"),
            "service_levels": ("Priority", "Taken in charge", "Workaround", "Fix"),
            "risks": ("Risk", "Consequence", "Prevention", "Owner"),
            "indicators": ("Indicator", "Target", "Measurement", "Frequency"),
            "references": ("Client", "Year and duration", "Value and team", "Services", "Result", "What it brings to this contract")}}
PLACEHOLDER = re.compile(r"\{\{\s*(?:\w+\s*[:.]\s*)?(\w+)\s*\}\}")  # {{team}}, {{bid_plan:team}}


FIGURE = re.compile(r"(\d+(?:[.,]\d+)?) ?(?:working |business |calendar )?(%|min|h(?:ours?|eures?)?\b|days?\b|jours?\b|weeks?\b|semaines?\b|months?\b|mois\b)")
UNITS = {"j": "d", "s": "w", "h": "h", "d": "d", "w": "w", "%": "%"}


def figures(text: str) -> set[tuple[str, str]]:
    """The percentages and durations of a text: ("95", "%"), ("4", "h"). The same in both languages."""
    return {(n.replace(",", "."), "min" if u == "min" else UNITS.get(u[0], "month")) for n, u in FIGURE.findall(fold(text))}


def approved_figures(asked: str) -> set[tuple[str, str]]:
    """What the firm may promise: its house standards, and what the tender itself asks for."""
    standards = " ".join(get_record(i)["summary"] for i in record_ids() if i.startswith("MET-"))
    standards = re.sub(r"\b(two|three|six)[- ]", lambda m: {"two": "2 ", "three": "3 ", "six": "6 "}[m.group(1)], standards)
    return figures(standards) | figures(asked) | {("0", "%"), ("100", "%")}


def validate(raw: dict, known: set[str], language: str, blockers: list[dict], asked: str = "") -> dict:
    """The model's rows as short strings without internal ids. Dropped: a person or a reference that is not in the
    knowledge base, a row that tells the buyer about a certification or a service the firm lacks, and a promise in figures that
    nobody approved ("99.8%", "in 2 minutes")."""
    banned = unavailable(blockers)
    promised = re.search(r"(?:disponibilit|availability)[^.]*\d+(?:[.,]\d+)? ?%", fold(asked))  # the tender sets the figure
    plan = {}
    for key in TOOL["function"]["parameters"]["properties"]:
        rows = [{k: v.strip() if k in ("cv_id", "ref_id", "deputy") else symbols(without_ids(v), language).strip() for k, v in r.items()}
                for r in ({k: re.sub(r"\s+", " ", str(v)).replace("|", "/")[:400] for k, v in r.items()}
                          for r in object_list(raw.get(key), key))][:12]
        id_key = {"team": "cv_id", "references": "ref_id"}.get(key)
        text = {id(r): " | ".join(r.values()) for r in rows}
        if key == "indicators" and not promised:  # the firm does not run the platforms: it cannot promise their availability
            rows = [r for r in rows if not re.search(r"disponibilit|availability|uptime", fold(r.get("indicator", "")))]
        if key in ("indicators", "service_levels"):
            rows = [r for r in rows if figures(text[id(r)]) <= approved_figures(asked)]
        plan[key] = [r for r in rows if (not id_key or r.get(id_key) in known) and not admissions(text[id(r)])
                     and not any(names_certification(text[id(r)], name) for name in banned)]
    return plan


def _person(cv_id: str) -> dict | None:
    return get_record(cv_id) if cv_id.startswith("CV-") else None


def _name(record: dict) -> str:
    return record["name"].replace("(fictional)", "").strip()


def _cells(key: str, r: dict, language: str) -> list[str]:
    fr = language == "FRA"
    if key == "team":
        cv, deputy = _person(r["cv_id"]), _person(r.get("deputy", ""))
        years = f"{cv['years']} {'ans' if fr else 'years'}" + (f" ; {', '.join(cv['certifications'])}" if cv["certifications"] else "")
        return [_name(cv), r["role"], years, r["involvement"], r["tasks"], (_name(deputy) if deputy and deputy is not cv else "") + f" [{r['cv_id']}]"]
    if key == "references":
        ref = in_language(r["ref_id"], language)
        services = ref["services"] if isinstance(ref["services"], str) else "; ".join(ref["services"])
        if ref["technologies"]:
            services += f" ({', '.join(ref['technologies'])})"
        value = f"{ref['value_eur']:,} €".replace(",", " ") if fr else f"EUR {ref['value_eur']:,}"
        return [ref["client_type"], f"{ref['year']}, {ref['duration_months']} {'mois' if fr else 'months'}",
                f"{value}, {ref['team_size']} {'personnes' if fr else 'people'}", services, ref["outcome"], f"{r['relevance']} [{r['ref_id']}]"]
    if key == "indicators" and not r.get("source"):  # the model gave only an internal id: say what MET-010 measures on
        r = r | {"source": "Suivi des demandes" if fr else "Ticketing tool"}
    return [r.get(k, "") for k in TOOL["function"]["parameters"]["properties"][key]["items"]["properties"]]


def table(plan: dict, key: str, language: str) -> str:
    rows = [_cells(key, r, language) for r in plan.get(key, [])]
    if not rows:
        return ""
    head = HEADINGS[language][key]
    rows = [[re.sub(r"^[a-zà-ÿ](?=[a-zà-ÿ]{2})", lambda m: m.group().upper(), c) for c in cells] for cells in rows]
    return "\n".join("| " + " | ".join(cells) + " |" for cells in (head, ["---"] * len(head), *rows))


def fill(text: str, plan: dict, language: str, expected: dict[str, str]) -> str:
    """`text` with each {{table}} printed in place. `expected` gives each table its "### " heading ("" is the section's own):
    one the writer forgot goes at the end of that part, or of the section when the heading is not there."""
    text = re.sub(r"(?m)^#+\s*(?=\{\{)", "", text)  # a table is no heading
    for key, home in expected.items():
        if key not in PLACEHOLDER.findall(text):
            parts = re.split(r"(?m)^(?=### )", text)
            at = next((i for i, p in enumerate(parts) if fold(home) in fold(p.split("\n", 1)[0]) and p.startswith("### ")), -1) if home else 0
            parts[at] += f"\n\n{{{{{key}}}}}\n\n"
            text = "".join(parts)
    text = PLACEHOLDER.sub(lambda m: f"\n\n{table(plan, m.group(1), language)}\n\n" if m.group(1) in expected else "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()
