"""The French of what the review app says. The checks and the agents word everything in English, once; this turns it into French
for a visitor whose interface is in French. A sentence it does not know (a new run) stays as it is: English, never wrong."""
from __future__ import annotations

import json
import re
from functools import lru_cache

from tw.config import DATA
from tw.kb import in_language

# Sentences with a name, a number or a quotation inside. What the buyer or the draft wrote is quoted, never translated.
PATTERNS = [(re.compile(pattern, re.S), french) for pattern, french in (
    (r"The firm does not hold (?P<a>[^;]+)\.", "L'entreprise n'a pas : {a}."),
    (r"A minimum turnover of (?P<n>[\d,]+) EUR is above the firm's revenue\.", "Le chiffre d'affaires minimum de {n} € dépasse celui de l'entreprise."),
    (r"(?P<n>\d+) references asked, the firm has (?P<a>\d+)\.", "{n} références demandées, l'entreprise en a {a}."),
    (r"(?P<n>\d+) distinct references", "{n} références distinctes"),
    (r"a named person with at least (?P<n>\d+) years of experience", "une personne nommée ayant au moins {n} ans d'expérience"),
    (r"Citations of records that do not exist: (?P<a>.+)\. Remove them\.", "Le texte cite des fiches qui n'existent pas : {a}. Retirez-les."),
    (r"The firm does not hold (?P<a>.+?); rewrite: (?P<q>.+)", "L'entreprise n'a pas : {a}. À réécrire : {q}"),
    (r"Unsupported promise to obtain (?P<a>.+?): the knowledge base .+?: (?P<q>\".+)", "Rien n'appuie la promesse d'obtenir : {a}. À retirer : {q}"),
    (r"Wrong firm fact \(.+?\): (?P<a>.+), the knowledge base says (?P<q>.+)\.", "Erreur sur l'entreprise : le texte dit {a}, les fiches disent {q}."),
    (r"Malformed characters .+? in (?P<n>\d+) place\(s\): (?P<a>.+?)\. Rewrite .+", "Lettres accentuées abîmées à {n} endroit(s) : {a}. À corriger."),
    (r"Missing section headings: (?P<a>.+) \(use .+", "Titres de partie manquants : {a}."),
    (r"Requirements not mentioned in the draft: (?P<a>.+)\.", "Exigences absentes du texte : {a}."),
    (r"The tender's language is French: .+", "L'appel d'offres est en français : toute la réponse doit l'être aussi."),
    (r"The tender's language is English: .+", "L'appel d'offres est en anglais : toute la réponse doit l'être aussi."),
    (r"Internal identifiers would reach the buyer: (?P<a>.+?)\. Cite records .+", "L'acheteur verrait des codes internes : {a}. Retirez-les."),
    (r"The firm does not have (?P<a>.+): the bid manager handles it\. .+", "L'entreprise n'a pas : {a}. N'en parlez pas dans la réponse."),
    (r"The buyer would read that the firm falls short; .+?: (?P<q>\".+)", "L'acheteur lirait que l'entreprise ne répond pas à une exigence. À retirer : {q}"),
    (r"(?P<a>R-\d+) carries (?P<n>[\d.]+) points, the most: its section (?P<q>\".+?\") must .+",
     "Le critère qui compte le plus ({n} points) doit avoir la partie la plus longue et la plus précise : {q}."),
    (r"Split (?P<q>\".+?\") \(.+", "Découpez la partie {q} avec des sous-titres."),
)]


@lru_cache
def _known() -> dict:
    return json.loads((DATA / "demo" / "french.json").read_text(encoding="utf-8"))


def spaced(text: str) -> str:
    """French puts a space that never breaks before : ; ? ! % € and inside its quotation marks."""
    return re.sub(r"« ", "«\u00a0", re.sub(r" (?=[:;?!%€»])", "\u00a0", text))


def say(text: str | None) -> str | None:
    if not text:
        return text
    if known := _known()["said"].get(text):
        return spaced(known)
    for pattern, french in PATTERNS:
        if m := pattern.fullmatch(text):
            return spaced(french.format(**{k: v.replace(",", "\u202f") if k == "n" else v for k, v in m.groupdict().items()}))
    return text


def record_line(record_id: str) -> dict[str, str] | None:
    """tw.present.record_line, in French."""
    r, known = in_language(record_id, "FRA"), _known()["records"].get(record_id)
    if r is None:
        return None
    name, detail = r.get("name", ""), ""
    if record_id.startswith("REF-"):
        name = f"{r['client_type']}, {r['year']}"
        detail = (f"{r['outcome']}. {r['services'][0].upper()}{r['services'][1:]}. {r['duration_months']} mois, {r['team_size']} personnes, "
                  f"{r['value_eur']:,} €.")
        detail = re.sub(r"(?<=\d),(?=\d{3})", "\u202f", detail)
    elif record_id.startswith("CV-"):
        name = r["name"].replace(" (fictional)", "")
        skills = ", ".join(_known()["skills"].get(s, s) for s in r["skills"])
        detail = f"{r['role']}, {r['years']} ans d'expérience. Compétences : {skills}."
    elif record_id.startswith("CERT-"):
        name = f"certificat {r['name']}"
        detail = f"Valable jusqu'au {'/'.join(reversed(r['valid_until'].split('-')))}. Couvre {known}."
    elif record_id.startswith("MET-") and known:
        name, detail = f"méthode de l'entreprise : {known[0]}", known[1]
    elif record_id.startswith("PART-") and known:
        name, detail = "partenaire", known
    elif record_id == "FIRM":
        detail = f"{r['headcount']} personnes, créée en {r['founded']}, bureaux à {', '.join(r['offices'])}."
    return {"name": spaced(name[:1].upper() + name[1:]), "detail": spaced(detail[:1].upper() + detail[1:])}


def in_french(bid: dict) -> dict:
    """The fields of a review that the app words itself. The buyer's text, the draft and the question stay in the tender's language."""
    decision = bid["decision"]
    if decision:
        decision = decision | {
            "blockers": [b | {"detail": say(b["detail"])} for b in decision["blockers"]],
            "fit": decision["fit"] | {"items": [i | {"item": say(i["item"]), "why": say(i["why"])} for i in decision["fit"]["items"]]}
            if decision.get("fit") else {}}
    return bid | {
        "decision": decision,
        "requirements": [r | {"name": say(r["name"]), "missing": say(r.get("missing"))} for r in bid["requirements"]],
        "issues": [say(i) for i in bid["issues"]],
        "warnings": [w | {"why": say(w["why"])} for w in bid["warnings"]],
        "lacking": lacking(bid["lacking"]),
        "records": {i: record_line(i) or r for i, r in bid["records"].items()}}


def lacking(items: list[dict[str, str]]) -> list[dict[str, str]]:
    return [{"item": say(i["item"]), "why": say(i["why"])} for i in items]
