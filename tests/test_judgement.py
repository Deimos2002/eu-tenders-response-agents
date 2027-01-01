"""What the graph must judge, not only write: does the work fit the firm, who does it, and does the proof match the text."""
import asyncio
import json

import pytest

from tests.test_m2 import TID, _call, scripted_model
from tw.agents.multi import run_multi, validate_claims, validate_fit
from tw.evals.judgement import score_claims, score_fit
from tw.evals.run import load_gold
from tw.qualify import substantiate
from tw.verify import invented_partners

REFS = {"id": "R-07", "text": "Le candidat présente au moins trois références similaires réalisées depuis 2022.", "mandatory": True, "points": None}
GDPR = {"id": "R-06", "text": "Le titulaire agit en tant que sous-traitant au sens du RGPD.", "mandatory": True, "points": None}


def row(req_id, status="covered", evidence=("REF-002", "REF-003")):
    return {"req_id": req_id, "section": "", "status": status, "evidence": list(evidence)}


def test_proof_is_what_the_answer_cites_not_what_was_planned():
    draft = "## Références\nTrois projets [REF-001] [REF-007] [REF-014], menés par [CV-02]. [R-07]\n\n## Matrice de conformité\n- R-07: couvert [REF-002]\n"
    assert substantiate([row("R-07")], [REFS], draft)[0] | {"section": ""} == row("R-07", evidence=("REF-001", "REF-007", "REF-014")) | {"missing": None}


def test_an_answer_that_cites_nothing_is_weak_proof():
    got = substantiate([row("R-06", evidence=("MET-004",))], [GDPR], "## Sécurité\nNous signons un accord de sous-traitance. [R-06]\n")[0]
    assert (got["status"], got["evidence"], got["missing"]) == ("partial", [], "a record that proves it")


@pytest.mark.parametrize("text", ["See appendix 6.", "Award criterion R-01 (60 points). See section 'Ground for decision' in the call for tenders.",
                                  "Please consult the procurement documents.", "Award criterion: consult the procurement documents (weight 70 points)."])
def test_a_criterion_kept_in_another_document_is_unclear_not_answered(text):
    req = {"id": "R-01", "text": text, "mandatory": True, "points": 60}
    got = substantiate([row("R-01", evidence=("FIRM",))], [req], "## Method\nOur method [FIRM]. [R-01]\n")[0]
    assert got["status"] == "unclear" and got["evidence"] == []


def test_partners_that_the_records_do_not_list_are_found():
    assert invented_partners("Le centre d'appel 24/7 est assuré par notre prestataire d'exploitation. Le site est repris.")
    assert invented_partners("Our hardware supplier keeps spare parts.")
    for fine in ("L'hébergement est confié à notre partenaire d'hébergement souverain.", "Tests d'intrusion menés par notre prestataire PASSI.",
                 "Nous agissons en qualité de sous-traitant au sens du RGPD.", "L'ancien prestataire transmet ses dossiers.",
                 "Our sovereign cloud partner hosts the data."):
        assert not invented_partners(fine), fine


def test_fit_is_decided_from_records_not_from_the_model_word():
    item = {"item": "Radar", "main": True, "who": "ours", "record_ids": [], "why": ""}
    assert validate_fit({"items": [item]})["verdict"] == "outside"  # "ours" with no project to show for it
    assert validate_fit({"items": [item | {"record_ids": ["REF-999"]}]})["verdict"] == "outside"
    assert validate_fit({"items": [item | {"record_ids": ["REF-007"]}]})["verdict"] == "core"
    assert validate_fit({"items": [item | {"record_ids": ["REF-007"]}, item | {"main": False, "who": "nobody"}]})["verdict"] == "core"  # a small part missing does not change the kind of work
    assert validate_fit({"items": [item | {"record_ids": ["REF-007"]}, item | {"who": "nobody"}]})["verdict"] == "partly"
    assert validate_fit({"items": [item | {"who": "partner", "record_ids": ["PART-01"]}]})["verdict"] == "partly"
    assert validate_fit({"items": [item | {"who": "partner", "record_ids": []}]})["verdict"] == "outside"
    assert validate_fit({})["verdict"] == "unknown"  # never a fit by default


def test_a_claim_is_only_reported_when_the_draft_makes_it():
    raw = {"unsupported": [{"quote": "Nous tenons un stock de pièces", "why": "No record of spare parts"}, {"quote": "Jamais écrit", "why": "x"}]}
    assert [c["quote"] for c in validate_claims(raw, "Nous tenons un stock de pièces critiques.")] == ["Nous tenons un stock de pièces"]


def _with(llm, **answers):
    """The scripted model with some tools answered differently."""
    real = llm.respond

    def respond(messages, tools):
        name = tools[0]["function"]["name"] if tools else ""
        return _call(name, answers[name](messages)) if name in answers else real(messages, tools)
    llm.respond = respond
    return llm


RADAR = {"submit_work": lambda m: {"items": [{"item": "Maintenance de radars", "main": True}]},
         "submit_fit": lambda m: {"items": [{"number": 1, "who": "nobody", "record_ids": [], "why": "No radar work in the records"}]}}


def test_work_that_is_not_ours_is_not_drafted_unless_asked():
    llm, seen = scripted_model(load_gold(TID))
    res = asyncio.run(run_multi(TID, _with(llm, **RADAR), draft_anyway=False))
    assert res.finished and res.error is None and res.draft == "" and seen["writer"] == 0
    assert res.decision["fit"]["verdict"] == "outside" and res.decision["fit"]["items"][0]["why"] == "No radar work in the records"
    llm, seen = scripted_model(load_gold(TID))
    res = asyncio.run(run_multi(TID, _with(llm, **RADAR)))
    assert res.draft and "Maintenance de radars" in json.dumps(seen["writer_prompts"], ensure_ascii=False)  # told what to leave out


def test_an_unsupported_claim_goes_back_to_the_writer():
    claim = "Nous tenons un stock de pièces critiques."
    llm, seen = scripted_model(load_gold(TID), first_draft_extra=claim)
    found = lambda m: {"unsupported": [{"quote": claim, "why": "No record of spare parts"}]}  # noqa: E731
    res = asyncio.run(run_multi(TID, _with(llm, submit_claims=found)))
    assert res.revisions == 1 and claim not in res.draft and res.claims == [] and not res.open_issues
    assert "No record of spare parts" in seen["writer_prompts"][-1]


def test_the_comparison_counts_costly_mistakes_apart():
    gold = {"a": [["core"], ""], "b": [["outside", "partly"], ""], "c": [["partly"], ""]}
    got = score_fit({"a": "outside", "b": "core", "c": "partly"}, gold)
    assert (got["right"], got["of"], got["bids_on_work_not_ours"], got["own_work_turned_down"]) == (1, 3, ["b"], ["a"])
    claims = {"false_claims": {"a": ["Nous tenons un stock", "Nous volons"]}, "true_claims": {"a": ["142 personnes"]}}
    got = score_claims({"a": ["Nous tenons un stock de pièces", "employant 142 personnes"]}, claims)
    assert (got["caught"], got["of"], got["true_claims_flagged"]) == (1, 2, [("a", "142 personnes")])
