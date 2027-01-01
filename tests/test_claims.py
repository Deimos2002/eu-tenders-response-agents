"""The claims check: a reader doubts, code looks figures and names up in the records, a second reader settles."""
import asyncio
import hashlib
import json
import re

import pytest

from tests.test_judgement import _with
from tests.test_m2 import TID, scripted_model
from tw.agents.multi import passages, run_multi, unlike_records, validate_claims, validate_doubts
from tw.evals import claims
from tw.evals.run import load_gold


@pytest.mark.parametrize(("passage", "ids", "found"), [
    ("Nous avons migré 21 applications vers GCP.", ["REF-014"], ["21 applications"]),
    ("Nous avons migré 12 applications vers GCP.", ["REF-014"], []),
    ("2025, 24 mois | 540 000 €, 7 personnes | 99,8 % de disponibilité", ["REF-006"], []),
    ("18,4 millions d'euros en 2025, 142 personnes", ["FIRM"], []),
    ("Single sign-on for 6,000 agents with Keycloak and Azure AD", ["REF-007"], ["Azure", "Azure AD"]),
    ("Sofia Martel-Brun | 12 ans ; CISSP", ["CV-03"], ["CISSP"]),
    ("Sofia Martel-Brun | 100 ans", ["CV-04"], ["100 ans"]),  # the record says 10
    ("Sofia Martel-Brun | 2 \u00e0 3 jours par semaine, M6-M18\u00a0; P1 sous 4 heures", ["CV-03"], []),  # offers, and labels of months
])
def test_code_finds_the_figures_and_names_a_record_does_not_hold(passage, ids, found):
    assert unlike_records(passage, ids) == found


def test_a_long_cell_is_read_apart_with_the_name_of_its_row():
    long = "Maintenance de la plateforme, " + "formation de 400 agents et reprise des données " * 3
    got = passages(f"## Références\n| Client | Apport |\n| --- | --- |\n| Ville | 2025 | {long} |\n\nUne phrase. Une autre.")
    assert got == [("Références", "Client | Apport"), ("Références", "Ville | 2025"), ("Références", f"Ville | {long.strip()}"),
                   ("Références", "Une phrase."), ("Références", "Une autre.")]


def test_doubts_come_from_the_model_and_from_the_records():
    numbered = [("Références", "Nous avons migré 21 applications et formé 400 agents."), ("Méthode", "Nos sprints durent 3 semaines.")]
    raw = {"facts": [{"n": 1, "records": ["REF-014"]}, {"n": 2, "records": ["MET-002"]}, {"n": 9, "records": ["REF-001"]}],
           "doubts": [{"n": 1, "words": "formé 400 agents"}, {"n": 7, "words": "nulle part"}]}
    # 400 is already in the model's own words; the sprints are an offer, which no project record could show.
    assert [d["words"] for d in validate_doubts(raw, numbered)] == ["formé 400 agents", "21 applications"]


def test_only_facts_about_the_firm_and_work_it_does_not_do_are_reported():
    doubts = [{"words": w, "passage": w} for w in ("a", "b", "c", "d", "e")]
    raw = {"verdicts": [{"number": 1, "about": "firm", "excluded": False, "proved": False, "why": "No record shows it."},
                        {"number": 2, "about": "firm", "excluded": False, "proved": True},
                        {"number": 3, "about": "contract", "excluded": False, "proved": False},
                        {"number": 4, "about": "contract", "excluded": True, "proved": False, "why": "The firm runs no SOC."}]}
    assert [c["quote"] for c in validate_claims(raw, doubts)] == ["a", "d", "e"]  # "e" got no answer: a person looks at it


def test_a_presence_a_name_or_the_buyer_is_never_a_false_claim():
    words = ["2 à 3 jours par semaine", "M0-M12", "50 %", "Nadia Ferrant", "signé par le GIE ORAS", "notre partenaire de Lille", "12 ans"]
    doubts = [{"words": w, "passage": f"{w} du temps"} for w in words]
    raw = {"verdicts": [{"number": n, "about": "contract" if n in (5, 6) else "firm", "excluded": n in (5, 6), "proved": False} for n in range(1, 8)]}
    assert [c["quote"] for c in validate_claims(raw, doubts, "GIE ORAS")] == ["notre partenaire de Lille", "12 ans"]


def test_an_unsupported_claim_goes_back_to_the_writer():
    claim = "Nous tenons un stock de pièces critiques."
    llm, seen = scripted_model(load_gold(TID), first_draft_extra=claim)

    def doubt(messages):
        lines = re.findall(r"^\[(\d+)\] .*stock de pièces", messages[-1]["content"], re.M)
        return {"facts": [], "doubts": [{"n": int(n), "words": claim} for n in lines]}

    settled = {"verdicts": [{"number": 1, "about": "firm", "excluded": False, "proved": False, "why": "No record of spare parts"}]}
    res = asyncio.run(run_multi(TID, _with(llm, submit_doubts=doubt, submit_verdicts=lambda m: settled)))
    assert res.revisions == 1 and claim not in res.draft and res.claims == [] and not res.open_issues
    assert "No record of spare parts" in seen["writer_prompts"][-1]


def test_a_flag_counts_only_when_it_is_about_the_edited_words():
    edit = {"find": "12 ans", "replace": "12 ans ; CISSP", "claim": "CISSP", "false": True, "kind": "person"}
    text = "Sofia, 12 ans ; CISSP, dirige l'équipe."
    assert claims.edited("Sofia, 12 ans, dirige l'équipe.", [edit]) == text
    assert claims.touches("12 ans ; CISSP", edit, text) and not claims.touches("dirige l'équipe", edit, text)
    got = claims.score({"t": [{"quote": "CISSP"}, {"quote": "dirige l'équipe"}]}, {"t": [edit]}, {"t": text})
    assert (got["caught"], got["false"], got["other_flags"]) == (1, 1, 1)

def test_a_correction_is_read_again_only_where_the_draft_changed():
    extra = "Nous tenons un stock."
    llm, _ = scripted_model(load_gold(TID), first_draft_extra=extra)
    sizes = []

    def doubt(messages):
        lines = re.findall(r"^\[(\d+)\] (.*)", messages[-1]["content"], re.M)
        sizes.append(len(lines))
        return {"facts": [], "doubts": [{"n": int(n), "words": extra} for n, p in lines if extra in p]}

    settled = {"verdicts": [{"number": 1, "about": "firm", "excluded": False, "proved": False, "why": "No record"}]}
    res = asyncio.run(run_multi(TID, _with(llm, submit_doubts=doubt, submit_verdicts=lambda m: settled)))
    assert res.revisions == 1 and sizes and sum(sizes) <= len(passages(res.draft)) + 5


def test_the_published_numbers_are_those_of_the_report():
    def published(version: str) -> tuple:
        got = claims.summary("test", json.loads((claims.RUNS / version / "test.json").read_text(encoding="utf-8")))
        return got["caught"], got["false"], got["traps_flagged"], got["traps"], got["other_judged"]

    assert published("one-reader") == (30, 60, 10, 36, {"right": 1, "wrong": 9})
    assert published("cbb2762") == (45, 60, 1, 36, {"debatable": 4, "right": 4, "wrong": 46})
    assert published("after-fixes") == (45, 60, 1, 36, {"debatable": 4, "right": 4, "wrong": 15})
    page = (claims.ROOT / "docs" / "09-false-claims.md").read_text(encoding="utf-8")
    assert hashlib.sha256((claims.CASES / "test.json").read_bytes()).hexdigest() in page
