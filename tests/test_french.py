"""A visitor whose interface is in French reads French: nothing the app words itself is left in English."""
import json
import re

import pytest

from tw import french, web
from tw.config import DATA

RUNS = json.loads((DATA / "demo" / "runs.json").read_text(encoding="utf-8"))
ENGLISH = re.compile(r"\b(?:the|and|with|firm|records?|does|not|no|house|year|certificate|has|from|provide|sells?|months|people)\b", re.I)


def review(tender_id: str, lang: str) -> web.Bid:
    run = RUNS[tender_id]
    return web._bid({"id": "00000000-0000-4000-8000-000000000000", "tender_id": tender_id, "live": False, "status": "review",
                     "draft": run["draft"], "run": run}, lang)


def worded(bid: web.Bid) -> list[str]:
    """Every sentence the app words itself, without the buyer's titles and what is quoted."""
    fit = bid.decision.fit.items if bid.decision else []
    said = [i.item for i in fit] + [i.why for i in fit] + [b.detail for b in (bid.decision.blockers if bid.decision else [])]
    said += [w.why for w in bid.warnings] + [r.missing for r in bid.requirements if r.missing] + [x for i in bid.lacking for x in (i.item, i.why)]
    said += [x for r in bid.records.values() for x in r.values()] + [r.name for r in bid.requirements if not r.points]
    return said + [re.sub(r'".*?"', "", i) for i in bid.issues]


@pytest.mark.parametrize("tender_id", sorted(RUNS))
def test_nothing_is_left_in_english(tender_id):
    assert [t for t in worded(review(tender_id, "fr")) if ENGLISH.search(t)] == []


def test_what_the_buyer_and_the_draft_say_is_not_translated():
    fr, en = review("458806-2026", "fr"), review("458806-2026", "en")
    assert (fr.draft, fr.buyer_draft, fr.title) == (en.draft, en.buyer_draft, en.title)
    assert [(r.text, r.passage, r.question, r.status) for r in fr.requirements] == [(r.text, r.passage, r.question, r.status) for r in en.requirements]


@pytest.mark.parametrize("english, said", [
    ("The firm does not hold ISO 14001.", "L'entreprise n'a pas\u00a0: ISO 14001."),
    ("A minimum turnover of 40,000,000 EUR is above the firm's revenue.", "Le chiffre d'affaires minimum de 40\u202f000\u202f000\u00a0€ dépasse celui de l'entreprise."),
    ("5 references asked, the firm has 3.", "5 références demandées, l'entreprise en a 3."),
    ("Citations of records that do not exist: REF-999. Remove them.", "Le texte cite des fiches qui n'existent pas\u00a0: REF-999. Retirez-les."),
    ("A sentence of a new run.", "A sentence of a new run."), ("", ""), (None, None)])
def test_sentences_with_a_name_or_a_number(english, said):
    assert french.say(english) == said


def test_the_reason_written_by_code_has_its_french():
    from tw.agents.multi import NO_PROJECT

    assert french.say(NO_PROJECT) != NO_PROJECT


def test_every_issue_of_the_checks_has_its_french():
    from tw import findings

    found = {"unknown_citations": ["REF-999"], "false_certification_claims": [{"certification": "HDS", "sentence": "We are certified."}],
             "certification_promises": [{"certification": "HDS", "sentence": "We will be."}], "wrong_firm_facts": [{"fact": "headcount", "found": "150", "expected": "142"}],
             "malformed_characters": [{"text": "\u00c3\u00a9", "kind": "mojibake"}]}
    for kind in findings.KINDS:
        for issue in kind.issues(found.get(kind.field, [])):
            assert french.say(issue) != issue and not ENGLISH.search(re.sub(r'".*?"', "", french.say(issue)))


def test_the_language_comes_from_the_request():
    assert [web.language(h) for h in ("fr", "fr-FR,fr;q=0.9,en;q=0.8", "en-GB,fr;q=0.5", "de", None)] == ["fr", "fr", "en", "en", "en"]
