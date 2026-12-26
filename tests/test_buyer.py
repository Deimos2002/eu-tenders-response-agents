"""The buyer's version of a draft and the checks before it leaves the firm (review findings 1, 2, 4, 5 and 6)."""
import asyncio
import io

import pytest
from docx import Document

from tests.test_m2 import TID, scripted_model
from tw.agents.multi import buyer_issues, run_multi
from tw.buyer import admissions, buyer_text, fix_french, french_issues, leaks, merge_sections
from tw.evals.run import load_gold
from tw.export import to_docx
from tw.qualify import bid_decision, substantiate
from tw.web import deadline_status

REQS = [
    {"id": "R-01", "text": "Pertinence de la méthodologie", "mandatory": False, "points": 60},
    {"id": "R-03", "text": "Prix des prestations", "mandatory": False, "points": 30},
    {"id": "R-06", "text": "Le candidat présente au moins trois références de prestations similaires réalisées depuis 2022.",
     "mandatory": True, "points": None},
    {"id": "R-07", "text": "Le candidat désigne un responsable de prestation justifiant d'au moins dix ans d'expérience "
                           "et joint les CV de l'équipe.", "mandatory": True, "points": None},
    {"id": "R-12", "text": "Le titulaire est certifié ISO/IEC 20000-1 pour la gestion des services informatiques.",
     "mandatory": True, "points": None},
]
MATRIX = [{"req_id": "R-01", "section": "Méthodologie", "status": "covered", "evidence": ["MET-001"]},
          {"req_id": "R-03", "section": "", "status": "out_of_scope", "evidence": []},
          {"req_id": "R-06", "section": "Références", "status": "covered", "evidence": ["REF-001"]},
          {"req_id": "R-07", "section": "Équipe proposée", "status": "covered", "evidence": ["CV-01"]},
          {"req_id": "R-12", "section": "Sécurité", "status": "gap", "evidence": []}]
# What the reviewer saw on the Lyon tender: ids in brackets, parentheses and running text, an admission, a matrix.
DRAFT = """## Méthodologie
(R-01, R-08)
Organisation et méthode de travail (R-01) : un cadre ITIL pour la TMA (MET-001) [MET-001][MET-002][FIRM].
Addressing R-07. Hélène Varnier dirige la prestation [CV-01].

## Sécurité
ISO/IEC 20000-1 (R-12) : écart (gap) identifié, Quorvelle ne dispose pas aujourd'hui de la certification.

## Matrice de conformité
- R-01: couvert [MET-001]
- R-12: gap
"""


def test_buyer_text_carries_no_internal_id_status_or_blocked_line():
    text = buyer_text(DRAFT, REQS, MATRIX, "FRA")
    assert leaks(text) == []
    assert "20000" not in text and "écart" not in text  # the line about the blocked requirement is gone
    assert "Hélène Varnier dirige la prestation." in text
    assert "| Pertinence de la méthodologie | Voir la section « Méthodologie » |" in text
    assert "| Prix des prestations | Offre financière |" in text
    gap_criterion = [m | {"status": "gap"} if m["req_id"] == "R-01" else m for m in MATRIX]
    assert "Hélène Varnier" in buyer_text(DRAFT.replace("Addressing R-07.", "[R-01]"), REQS, gap_criterion, "FRA")
    quoted = [{"id": "R-01", "text": "Award criterion R-01 (65 points)", "mandatory": False, "points": 65}]
    assert leaks(buyer_text("## Compliance matrix\n- R-01: covered\n", quoted, MATRIX[:1], "ENG")) == []


@pytest.mark.parametrize("text,found", [
    ("Voir REF-003 (2022).", ["REF-003"]), ("Addressing R-07.", ["R-07"]), ("Statut : gap.", ["gap"]),
    ("Notre SMSI CERT-ISO27001 et notre profil FIRM.", ["CERT-ISO27001", "FIRM"]), ("Une réponse propre.", []),
])
def test_leak_check_finds_every_internal_id_pattern_and_gap(text, found):
    assert leaks(text) == found


@pytest.mark.parametrize("line,buyer", [
    ("Développeurs et support (liste jointe en CV-08 à CV-12) pour la TMA. [CV-08] [R-01]", "Développeurs et support pour la TMA."),
    ("Équipe web et data (CV-08 à CV-12) pour la TMA.", "Équipe web et data pour la TMA."),
    ("Team (CV-08 to CV-12), see (evidence: MET-001).", "Team, see."),
    ("Plateforme (Keycloak, voir REF-007).", "Plateforme (Keycloak, voir REF-007)."),  # more than a pointer: the check stops it
])
def test_a_pointer_to_a_range_of_records_is_not_sent_to_the_buyer(line, buyer):
    assert buyer_text(f"## Méthodologie\n{line}\n", REQS, MATRIX, "FRA") == f"## Méthodologie\n{buyer}\n"


def test_a_draft_in_the_wrong_language_is_sent_back():
    state = {"requirements": REQS, "evidence": MATRIX, "language": "ENG"}
    french = "## Methodology\nQuorvelle Conseil propose une méthode et des livrables pour la prestation [MET-001]. [R-01]\n"
    assert any("English" in i for i in buyer_issues(french, state))


def test_leaks_and_admissions_fail_the_draft_in_review():
    state = {"requirements": REQS, "evidence": MATRIX, "language": "FRA"}
    leaky = "## Méthodologie\nNotre méthode s'appuie sur REF-003. [R-01]\n"
    assert any("REF-003" in i for i in buyer_issues(leaky, state))
    admitting = "## Méthodologie\nQuorvelle Conseil ne détient pas la certification ISO 14001. [R-01]\n"
    assert any("falls short" in i for i in buyer_issues(admitting, state))
    assert buyer_issues("## Méthodologie\nQuorvelle Conseil conduit la prestation selon ITIL [MET-001]. [R-01]\n", state) == []


@pytest.mark.parametrize("sentence", [
    "Quorvelle Conseil ne dispose pas aujourd'hui de la certification ISO/IEC 20000-1.",
    "Il existe des mesures internes mais pas de certification ISO 14001.",
    "We do not hold ISO 14001 today.",
    "Le seul écart identifié est l'absence d'ISO/IEC 20000-1.",
])
def test_admissions_of_a_missing_mandatory_requirement_are_found(sentence):
    assert admissions(sentence)


def test_scope_limits_and_plain_negations_are_not_admissions():
    assert admissions("Quorvelle Conseil holds ISO/IEC 27001 for consulting and maintenance (not hosting).") == []
    assert admissions("Aucune donnée n'est transférée hors de l'Union européenne.") == []


def test_bid_decision_flags_unmet_mandatory_requirements_before_drafting():
    evidence = [{"req_id": m["req_id"], "status": m["status"]} for m in MATRIX]
    decision = bid_decision(REQS, evidence)
    assert decision["verdict"] == "no_go_unless_partner"
    assert [(b["req_id"], b["kind"]) for b in decision["blockers"]] == [("R-12", "certification")]
    rich = [{"id": "R-20", "text": "Chiffre d'affaires annuel minimum de 50 M€.", "mandatory": True},
            {"id": "R-21", "text": "At least twenty references since 2025.", "mandatory": True},
            {"id": "R-22", "text": "Chiffre d'affaires annuel minimum de 5 M€.", "mandatory": True}]
    kinds = {b["req_id"]: b["kind"] for b in bid_decision(rich, [])["blockers"]}
    assert kinds == {"R-20": "turnover", "R-21": "references"}
    assert bid_decision(REQS[:4], evidence)["verdict"] == "go"
    scored = [{"id": "R-02", "text": "Valeur technique", "mandatory": True, "points": 60}]
    assert bid_decision(scored, [{"req_id": "R-02", "status": "gap"}])["verdict"] == "go"


@pytest.mark.parametrize("text", [
    "Le candidat justifie d'un chiffre d'affaires annuel minimum de 40 000 000 €.",
    "Le candidat justifie d'un chiffre d'affaires annuel minimum de 40\u202f000\u202f000,00 € HT.",
    "Le candidat justifie d'un chiffre d'affaires annuel moyen supérieur à 40.000.000 euros.",
    "Le candidat justifie d'un chiffre d'affaires annuel de 40 000 k€ sur les 3 derniers exercices.",
    "The tenderer has a minimum annual turnover of EUR 40,000,000 over the last 3 years.",
    "The tenderer has a minimum annual turnover of €40m.",
    "Le candidat présente au moins cinquante (50) références similaires.",
    "Le candidat présente au moins vingt (20) références similaires.",
])
def test_bid_decision_reads_amounts_and_counts_as_tenders_write_them(text):
    """The firm has 18.4 M€ of revenue and 15 references: each of these is out of reach."""
    decision = bid_decision([{"id": "R-01", "text": text, "mandatory": True, "points": None}], [])
    assert decision["verdict"] == "no_go_unless_partner"


@pytest.mark.parametrize("text", [
    "Le candidat justifie d'un chiffre d'affaires annuel minimum de 5 000 000 €.",
    "The tenderer has a minimum annual turnover of EUR 5,000,000.",
    "Le candidat présente au moins trois (3) références similaires depuis 2022.",
])
def test_bid_decision_does_not_block_what_the_firm_meets(text):
    assert bid_decision([{"id": "R-01", "text": text, "mandatory": True, "points": None}], [])["verdict"] == "go"


def test_years_written_in_words_and_digits_are_checked():
    req = {"id": "R-07", "text": "Le chef de projet justifie d'au moins quinze (15) ans d'expérience.", "mandatory": True}
    row = [{"req_id": "R-07", "status": "covered", "section": "", "evidence": []}]
    draft = "- Chef de projet : Sofia Martel-Brun, 12 ans d'expérience. [R-07]"
    assert "15 years" in substantiate(row, [req], draft)[0]["missing"]


def test_graph_keeps_the_blocked_certification_and_its_admission_out_of_the_buyer_version():
    gold = load_gold(TID)
    admission = "\n## Synthèse\nQuorvelle Conseil ne dispose pas de la certification ISO/IEC 20000-1 aujourd'hui.\n"
    llm, seen = scripted_model(gold, first_draft_extra=admission)
    res = asyncio.run(run_multi(TID, llm))
    assert res.decision["verdict"] == "no_go_unless_partner"
    assert {b["req_id"] for b in res.decision["blockers"]} == {"R-12"}
    assert seen["writer"] == 2 and not res.open_issues  # the reviewer sent the admission back
    assert "20000" not in buyer_text(res.draft, res.requirements, res.matrix, "FRA")


def test_covered_needs_the_concrete_element_asked_for():
    profiles = ("## Équipe proposée\nNous désignons un responsable de prestation de plus de dix ans d'expérience parmi "
                "nos profils seniors [CV-01] [CV-02]. [R-07]\n\n## Références\nTrois références [REF-001] [REF-002]. [R-06]\n")
    status = {m["req_id"]: m for m in substantiate(MATRIX, REQS, profiles)}
    assert status["R-07"]["status"] == "open" and "named person" in status["R-07"]["missing"]
    assert status["R-06"]["status"] == "open" and status["R-06"]["missing"] == "3 distinct references"
    named = ("## Équipe proposée\nHélène Varnier, directrice de mission (19 ans d'expérience), est responsable de la "
             "prestation [CV-01]. [R-07]\n\n## Références\n- Région [REF-001]\n- Hôpital [REF-002]\n- Mutuelle [REF-003]\n"
             "[R-06]\n")
    status = {m["req_id"]: m for m in substantiate(list(status.values()), REQS, named)}  # open flips back once answered
    assert status["R-07"]["status"] == "covered" and status["R-06"]["status"] == "covered"
    junior = "## Équipe proposée\nNous désignons Nadia Ferrant comme responsable de prestation [CV-05]. [R-07]\n"
    assert "10 years" in {m["req_id"]: m for m in substantiate(MATRIX, REQS, junior)}["R-07"]["missing"]


def test_french_check_finds_missing_accents_english_terms_and_symbols():
    found = " ".join(french_issues("La reversibilite et la securité sont suivies par le project manager dans un "
                                   "reporting mensuel ; certif. valide."))
    for expected in ("« réversibilité »", "« sécurité »", "« chef de projet »", "reporting", "certif."):
        assert expected in found
    assert french_issues("La réversibilité est assurée par le chef de projet, qui présente des comptes rendus "
                         "mensuels au comité de pilotage.") == []
    # The buyer's own term, and an English gloss after the French term, are accepted.
    assert french_issues("Un reporting mensuel et un carnet de produit (backlog).", "avec un reporting mensuel") == []


def test_word_export_is_structured_by_section_and_refuses_internal_ids():
    text = buyer_text(DRAFT, REQS, MATRIX, "FRA")
    doc = Document(io.BytesIO(to_docx(text, title="TMA Sign&Go", buyer="Métropole de Lyon", language="FRA")))
    headings = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert headings == ["Méthodologie", "Sécurité", "Matrice de conformité"]
    body = "\n".join(p.text for p in doc.paragraphs) + "".join(c.text for t in doc.tables for c in t._cells)
    assert leaks(body) == [] and "Offre financière" in body
    with pytest.raises(ValueError):
        to_docx("Voir REF-001.", title="t", buyer="b", language="FRA")


def test_deadline_status_marks_past_notices_as_closed():
    from datetime import date
    assert deadline_status("2026-07-30", date(2026, 12, 10)) == "closed"
    assert deadline_status("2027-01-15", date(2026, 12, 10)) == "open"
    assert deadline_status(None) == "unknown"


@pytest.mark.parametrize("before, after", [
    ("Le backlog est suivi.", "Le carnet de produit est suivi."),
    ("Le backlog produit et le product backlog.", "Le carnet de produit et le carnet de produit."),
    ("Un backlog de demandes, un backlog d'incidents.", "Un carnet de demandes, un stock d'incidents."),
    ("Réduction du backlog incidents de 60 %.", "Réduction du stock d'incidents de 60 %."),
    ("Un reporting mensuel et un Reporting d'activité.", "Un compte rendu mensuel et un Compte rendu d'activité."),
    ("Equipe projet, SECURITE et reversibilité.", "Équipe projet, SÉCURITÉ et réversibilité."),
    ("Carnet de produit (backlog).", "Carnet de produit (backlog)."),  # an accepted gloss stays
    ("Le monitoring est assuré.", "Le monitoring est assuré."),  # "la supervision" changes gender: left to the writer
    ("Le backlog-manager [REF-007].", "Le backlog-manager [REF-007]."),
])
def test_wording_with_one_safe_correction_is_fixed_without_the_writer(before, after):
    assert fix_french(before) == after


def test_the_buyers_own_word_is_kept():
    assert fix_french("Un reporting mensuel.", "avec un reporting mensuel") == "Un reporting mensuel."


def test_a_revision_replaces_only_the_sections_it_returns():
    old = "# Mémoire\n\n## Méthodologie\nancienne\n\n## Équipe\ninchangée\n\n## Matrice de conformité\n- R-01: covered\n"
    new = merge_sections(old, "Voici la correction.\n\n## méthodologie\nnouvelle\n", ["Méthodologie", "Équipe", "Matrice de conformité"])
    assert "nouvelle" in new and "ancienne" not in new and "inchangée" in new and "Voici" not in new
    assert new.startswith("# Mémoire") and new.index("nouvelle") < new.index("inchangée") < new.index("R-01")
    added = merge_sections(old, "## Calendrier\nM0\n", ["Méthodologie", "Équipe", "Calendrier", "Matrice de conformité"])
    assert added.index("inchangée") < added.index("M0") < added.index("Matrice")


def test_a_revision_with_every_section_is_a_new_draft():
    old = "## Méthodologie\nfrançais\n\n## Matrice\nx\n"
    new = "## Methodology\nEnglish\n\n## Matrix\ny\n"
    assert merge_sections(old, new, ["Methodology", "Matrix"]) == new


def test_french_issues_accept_certification_titles():
    assert french_issues("Thomas Leborgne, ISO 27001 Lead Implementer, appui RGPD.") == []
    assert french_issues("Le lead technique pilote les sprints.")
