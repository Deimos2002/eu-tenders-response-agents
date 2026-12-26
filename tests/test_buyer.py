"""The buyer's version of a draft and the checks before it leaves the firm (review findings 1, 2, 4, 5 and 6)."""
import asyncio
import io

import pytest
from docx import Document

from tests.test_m2 import TID, scripted_model
from tw.agents.multi import buyer_issues, run_multi
from tw.buyer import (
    _strip_ids,
    admissions,
    answered_in,
    bold_openings,
    bold_titles,
    bracket_ids,
    buyer_text,
    clean,
    correct,
    drop_id_headings,
    fix_french,
    french_issues,
    leaks,
    no_repeats,
    numbered_steps,
    once,
    paragraphs,
    point_up,
    requirement_lines,
    symbols,
    without_ids,
)
from tw.evals.run import load_gold
from tw.export import to_docx
from tw.qualify import bid_decision, shown_by_tables, substantiate
from tw.verify import malformed_characters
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
    assert "| Pertinence de la méthodologie | Voir la section «\u00a0Méthodologie\u00a0» |" in text
    assert "| Prix des prestations | Offre financière |" in text
    gap_criterion = [m | {"status": "gap"} if m["req_id"] == "R-01" else m for m in MATRIX]
    assert "Hélène Varnier" in buyer_text(DRAFT.replace("Addressing R-07.", "[R-01]"), REQS, gap_criterion, "FRA")
    quoted = [{"id": "R-01", "text": "Award criterion R-01 (65 points)", "mandatory": False, "points": 65}]
    assert leaks(buyer_text("## Compliance matrix\n- R-01: covered\n", quoted, MATRIX[:1], "ENG")) == []
    assert buyer_text("| 15 years ; PRINCE2 |", [], [], "ENG") == "| 15 years; PRINCE2 |\n"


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


@pytest.mark.parametrize("before, sent", [
    ("REF-007 et REF-009 sont proches.", "Notre référence « conseil départemental français » (2025) et notre référence « agence de l'Union européenne » (2024) sont proches."),
    ("**REF-001 (conseil régional, 2023) :** maintenance.", "**Conseil régional, 2023:** maintenance."),
    ("L'équipe de CV-02 (Karim Delaunoy) agit.", "L'équipe de Karim Delaunoy agit."),
    ("REF-003, REF-012, REF-007", ""),
    ("Conformément au bid_plan, l'équipe est complète.", "Conformément à notre proposition, l'équipe est complète."),
    ("Le rythme défini dans le bid_plan et décrit au plan d'opérations.", "Le rythme défini dans notre proposition et décrit dans notre proposition."),
    ("95 % selon notre standard (métrique issue du standard)", "95 % selon notre pratique habituelle"),
    ("Le kick-off ouvre le ticketing du buyer à chaque release.", "Le lancement ouvre le suivi des demandes de l'acheteur à chaque version."),
    ("Un monitoring continu, un handover final, la réunion de kick-off.", "Un suivi continu, un transfert final, la réunion de lancement."),
    ("Les horodatages du ticketing servent de source.", "Les horodatages du suivi des demandes servent de source."),
    ("Nous limitons les risques [MET-012, phases]. Accès [stake: Disponibilité (SSO)][R-04]", "Nous limitons les risques. Accès"),
    ("**Références aux exigences:** R-04, R-01, R-09.", ""),
    ("Chaque risque a un propriétaire et un plan d'action, selon MET-014. La demande est closée.",
     "Chaque risque a un propriétaire et un plan d'action. La demande est clôturée."),
    ("**La table présente les réunions. \n\n| A | B |\n| --- | --- |\n| a | b |\n\n.** Nous décidons ensemble.",
     "La table présente les réunions. \n\n| A | B |\n| --- | --- |\n| a | b |\n\nNous décidons ensemble."),
    ("Le registre est validé par l'acheteur. [MET-004],", "Le registre est validé par l'acheteur."),
    ("| Service requests | Testé en environnement d'acceptation, critères d'acceptance signés |",
     "| Demandes de service | Testé en environnement de recette, critères d'acceptation signés |"),
    ("Il est présent full time lors des migrations, conformément au plan d'opérations.", "Il est présent à temps plein lors des migrations."),
    ("We run the six-week plan in MET-012. Risks use the MET-014 register and are reported to meet R-09; it works.",
     "We run the six-week plan. Risks use the register and are reported; it works."),
    ("Cette prise en charge suit notre méthode MET-012 et garantit la suite.", "Cette prise en charge suit notre méthode et garantit la suite."),
    ("Nous organisons des tournées. [bid_plan: Coordination d'intervention et notification des parties prenantes]", "Nous organisons des tournées."),
    ("**Comment nous procédons :** triage quotidien. Ce dispositif répond précisément à R-03.", "Triage quotidien."),
    ("Les résultats sont remis. Ces dispositions répondent à R-04, R-01 et R-09.", "Les résultats sont remis."),
    ("Une re\u0301vo\u00adcation (handover) remise après la recette (logs, copies).", "Une révocation remise après la recette (journaux, copies)."),
])
def test_what_has_one_right_wording_needs_no_model(before, sent):
    assert _strip_ids(clean(before, "FRA")) == sent


def test_internal_words_of_an_english_draft_are_reworded():
    assert clean("Karim is full-time during takeover, as described in the bid plan.", "ENG") == "Karim is full-time during takeover."
    assert clean("Accepted as defined in the bid plan deliverable table. Bid plan phases remain.", "ENG") \
        == "Accepted as defined in the deliverable table. The phases remain."
    assert _strip_ids(clean("1) REF-007 (French council, 2025). Notice as per house standard; coverage follows the bid plan.", "ENG")) \
        == "1) French council, 2025. Notice as per our usual practice; coverage follows this proposal."


def test_titles_that_end_with_a_full_stop_are_bold_too():
    body = "\nNous agissons, dès M0, avec les équipes.\n\n"
    text = "### Méthode\n" + "".join(f"{t}.{body}" for t in ("Prise en charge", "Gestion des incidents", "Sécurité et sauvegardes"))
    assert clean(text, "FRA").count("**") == 6
    assert "**Prise en charge.**\n1. Accès" in clean(text.replace("Prise en charge.\nNous", "Prise en charge.\n1. Accès. Nous"), "FRA")
    assert "**" not in clean("### Méthode\nToute évolution est testée.\n\nChacun signe.\n\nTout est tracé.\n", "FRA")


def test_a_person_alone_in_a_cell_keeps_a_name():
    assert without_ids("CV-02") == "Karim Delaunoy" and without_ids("REF-007") == ""


def test_the_words_that_led_to_an_id_go_with_it():
    assert without_ids("Deletion certificate within 30 days as per MET-016.") == "Deletion certificate within 30 days."
    assert without_ids("Remise des sources comme prévu dans MET-016.") == "Remise des sources."


def test_a_cell_is_not_left_hanging_on_a_preposition():
    assert without_ids("compliance evidence for R-01 to R-11.") == "compliance evidence."


def test_a_blank_left_to_fill_is_a_leak():
    assert leaks(_strip_ids(clean("Contact : [nom du responsable].", "FRA"))) == ["[nom du responsable]"]


def test_a_defect_the_contract_treats_is_no_admission():
    assert not admissions("En cas de non-conformité majeure, nous mettons en place un plan d'action.")
    assert not admissions("En cas de rejet en recette pour non-conformité RGAA, nous corrigeons et respectons l'exigence.")
    assert not admissions("Tout écart par rapport à la cible déclenche une action corrective de notre équipe.")
    assert admissions("Nous signalons une non-conformité avec cette exigence.") and admissions("Un écart subsiste sur notre certification.")


def test_a_printed_table_answers_the_references_asked():
    reqs = [{"id": "R-06", "text": "Le candidat présente au moins trois références depuis 2022."}]
    assert shown_by_tables("| a [REF-001] |\n| b [REF-002] |\n| c [REF-003] |", ["references"], reqs) == ["R-06"]
    assert not shown_by_tables("| a [REF-001] |", ["references"], reqs) and not shown_by_tables("[REF-001] [REF-002] [REF-003]", ["risks"], reqs)


def test_each_numbered_list_of_the_word_file_starts_at_one():
    text = "## A\n1. Tri.\n2. Essai.\n\n## B\n1. Accord.\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n"
    doc = Document(io.BytesIO(to_docx(text, title="t", buyer="b", language="FRA")))
    assert [p.text for p in doc.paragraphs if p.text[:1].isdigit()] == ["1. Tri.", "2. Essai.", "1. Accord."]
    assert (len(doc.tables[0].rows), round(doc.sections[0].page_width.cm)) == (2, 21)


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
    ("Carnet de produit (backlog).", "Carnet de produit."),  # an accepted gloss stays
    ("Le monitoring est assuré.", "Le suivi est assuré."),
    ("Le backlog-manager [REF-007].", "Le backlog-manager [REF-007]."),
])
def test_wording_with_one_safe_correction_is_fixed_without_the_writer(before, after):
    assert fix_french(before) == after


def test_the_buyers_own_word_is_kept():
    assert fix_french("Un reporting mensuel.", "avec un reporting mensuel") == "Un reporting mensuel."


def test_a_correction_replaces_only_its_paragraphs_and_no_heading():
    old = "## Méthodologie\n### Méthode\nancienne\n\ninchangée\n\n## Équipe\nstable\n\n## Matrice de conformité\n- R-01: covered\n"
    assert paragraphs(old) == ["## Méthodologie\n### Méthode\nancienne", "inchangée", "## Équipe\nstable"]
    new = correct(old, [{"number": 1, "text": "[1] ### Méthode\nnouvelle\n\n## Ajout\nautre\n\n## Matrice de conformité\n- R-01: couvert"},
                        {"number": 9, "text": "ignorée"}, {"number": "2", "text": "ignorée"}])
    assert new == "## Méthodologie\n### Méthode\nnouvelle\n\n### Ajout\nautre\n\ninchangée\n\n## Équipe\nstable\n"
    assert correct(old, [{"number": 3, "text": ""}]).endswith("inchangée\n\n## Équipe\n")  # emptied, never without its title


@pytest.mark.parametrize("before, sent", [
    ("Activé selon MET-016 ; ateliers.", "Activé; ateliers."),
    ("Les SLA décrits dans MET-010 et MET-011 s'appliquent.", "Les SLA s'appliquent."),
    ("Sous ISO/IEC 27001 (CERT-ISO27001, MET-003, MET-017).", "Sous ISO/IEC 27001."),
    ("Le suppléant (Pierre-Alain Sorbier, CV-10) prend la main.", "Le suppléant (Pierre-Alain Sorbier) prend la main."),
    ("Réunion entre CV-01 et la Métropole.", "Réunion entre Hélène Varnier et la Métropole."),
    ("Référence complémentaire — REF-001 : TMA.", "Référence complémentaire: TMA."),
    ("Suivi mensuel [bid_plan, MET-002] [bid_plan].", "Suivi mensuel."),
    ("| Audit | annuel | [MET-005]", "| Audit | annuel |"),
    ("Reprise claire. [bid_plan.operations[0]]", "Reprise claire."),
    ("[REF-006] : Pour un conseil départemental, une TMA.", "Pour un conseil départemental, une TMA."),
])
def test_internal_ids_leave_the_sentence_whole(before, sent):
    assert _strip_ids(bracket_ids(before)) == sent


@pytest.mark.parametrize("sentence", ["Les étapes sont celles de MET-016 et suivent le calendrier.",
                                      "Cette séquence suit MET-016 et les livrables."])
def test_an_id_that_is_the_object_of_a_sentence_goes_back_to_the_writer(sentence):
    assert leaks(_strip_ids(bracket_ids(sentence))) == ["MET-016"]
    assert without_ids("rapports d'audit RGAA et MET-005") == "rapports d'audit RGAA"  # a table cell is no sentence


def test_steps_written_on_one_line_become_a_list():
    assert numbered_steps("Suivi : 1) tri 2) essai 3) accord") == "Suivi :\n\n1. tri\n2. essai\n3. accord"
    assert numbered_steps("1. Tri. 2. Essai. 3. Accord.") == "1. Tri.\n2. Essai.\n3. Accord."
    assert numbered_steps("RGAA 4.1 et 2 jours") == "RGAA 4.1 et 2 jours"


def test_a_heading_never_carries_a_requirement_id():
    assert drop_id_headings("### R-01\nTexte\n### R-08 — Accessibilité\nSuite").replace("  ", " ") == "Texte\n### Accessibilité\nSuite"


def test_the_references_of_a_table_count_for_the_paragraph_after_it():
    draft = "## Références\n| Ville [REF-001] |\n| Région [REF-002] |\n| Hôpital [REF-003] |\n\nTrois références. [R-06]\n"
    assert {m["req_id"]: m["status"] for m in substantiate(MATRIX, REQS, draft)}["R-06"] == "covered"


def test_a_corrected_paragraph_keeps_what_it_answers():
    assert correct("## Équipe\nHélène dirige. [R-07, R-08]\n", [{"number": 1, "text": "Hélène pilote. [R-07]"}]) == "## Équipe\nHélène pilote. [R-07] [R-08]\n"


def test_ordinary_words_are_not_internal_words():
    assert leaks("La réunion met en évidence les écarts. The takeover report lists gaps in the documentation; targets are met.") == []
    assert leaks("R-04 (gap)") == ["R-04", "gap"] and leaks("Voir les MET cités") == ["met"]


def test_a_part_written_twice_appears_once():
    first = "### Gouvernance\nUn comité mensuel. [R-01]\n\n### Méthode\nReprise. [R-02]"
    assert once(first + "\n\n### Gouvernance\nLe comité est mensuel. [R-01]") == first
    more = once(first + "\n\n### Gouvernance\nLe DPO y siège. [R-09]")
    assert more.count("### Gouvernance") == 1 and "Le DPO y siège. [R-09]" in more and more.endswith("[R-02]")
    assert once("Sans partie.\n\nDeux paragraphes.") == "Sans partie.\n\nDeux paragraphes."


def test_the_layout_of_a_draft_is_repaired_by_code():
    long = "Chaque modification suit une chaîne de contrôle : revue, tests automatisés et validation en recette avant production."
    assert no_repeats(f"{long} [R-01]\n\n### Suite\n\n{long}\n\nCourt.\n\nCourt.") == f"{long} [R-01]\n\n### Suite\n\nCourt.\n\nCourt."
    assert no_repeats(f"{long}\n\n{long} [R-02]").count(long) == 2  # the second answers something else
    titled = "### M\nAccès et droits : seuls des comptes.\n\nMaintenance corrective. L'équipe corrige.\n\nFin de contrat : trois mois."
    assert bold_openings(titled).count("**") == 6 and "**Maintenance corrective.** L'équipe" in bold_openings(titled)
    prose = "### M\nNous relevons les accès. Puis on trie.\n\nLe pilote signe. Il valide.\n\nFin de contrat : trois mois."
    assert bold_openings(prose) == prose
    table = "| a |\n| --- |\n| 1 |"
    assert "tableau ci-dessus" in point_up(f"{table}\n\nLe tableau ci-dessous dit qui décide.\n\n### Méthode\nSuite.")
    assert "tableau ci-dessous" in point_up(f"{table}\n\nLe tableau ci-dessous dit qui décide.\n\n{table}")
    assert bold_titles("Reprise de l'existant\n1. Lancement.\n2. Relevé.") == "**Reprise de l'existant**\n\n1. Lancement.\n2. Relevé."


def test_a_tag_alone_on_its_line_covers_its_section():
    draft = "## Équipe\nHélène Varnier dirige.\n\n| a | b |\n\n [R-07]\n\n## Sécurité\nChiffrement. [R-08]\n"
    assert "Hélène Varnier" in requirement_lines(draft, "R-07") and requirement_lines(draft, "R-08").strip() == "Chiffrement. [R-08]"


def test_a_corrected_table_keeps_its_columns():
    draft = "## P\n| a | b | c |\n| --- | --- | --- |\n| 1 | 2 | 3 |\n"
    fixed = correct(draft, [{"number": 1, "text": "| a | b | c |\n| --- | --- |\n| 1 | 2 | 4 |"}])
    assert fixed == draft.replace("| 1 | 2 | 3 |", "| 1 | 2 | 4 |")
    assert correct(draft, [{"number": 1, "text": "| a | b |\n| --- | --- |\n| 1 | 2 |"}]) == draft


def test_the_placeholder_for_ids_never_reaches_the_buyer():
    assert symbols("la matrice de conformité R-xx (toutes)", "FRA") == "la matrice de conformité (toutes)"
    assert symbols("compliance evidence for R-xx.", "ENG") == "compliance evidence for the requirements."
    assert symbols("a mapping to every R-xx, then tests", "ENG") == "a mapping to every requirement, then tests"
    assert symbols("mapping each R-xx requirement; mapping to R-xx | 100%", "ENG") == "mapping each requirement; mapping to the requirements | 100%"


def test_a_title_alone_on_its_line_opens_its_paragraph_in_bold():
    assert bold_titles("Reprise des sites\nNous relevons.\n\nFin de phrase.\nSuite.") == "**Reprise des sites.** Nous relevons.\n\nFin de phrase.\nSuite."
    kept = "REF-003, REF-012\n\nSur ce projet.\n\n| a | b |\n| c | d |\n\n### Titre\nTexte\n- point\n- autre"
    assert bold_titles(kept) == kept


def test_symbols_and_false_friends_are_written_as_a_public_buyer_writes_them():
    assert symbols("Cible >=95 % et ≤ 6 incidents", "FRA") == "Cible au moins 95 % et au plus 6 incidents"
    assert symbols("Target ≥ 95%", "ENG") == "Target at least 95%"
    assert fix_french("Le député prend la relève.") == "Le suppléant prend la relève."


def test_the_matrix_sends_the_buyer_to_the_section_that_says_the_most():
    draft = "## Compréhension\nBref. [R-04]\n\n## Sécurité\nUne réponse nettement plus longue et complète. [R-04]\n"
    assert answered_in(draft) == {"R-04": "Sécurité"}


def test_an_aside_that_repeats_the_words_before_it_goes():
    assert clean("| Compte rendu mensuel de TMA (compte rendu mensuel) | M1 |", "FRA") == "| Compte rendu mensuel de TMA | M1 |"
    assert clean("**Maintenance corrective — Comment nous procédons :** les incidents (tous)", "FRA") == "**Maintenance corrective:** les incidents (tous)"
    assert clean("The report (REF-001) is monthly (12 a year).", "ENG") == "The report [REF-001] is monthly (12 a year)."


def test_a_sentence_that_points_somewhere_is_no_title():
    text = "\n\n".join(["Voir le tableau des références. Parmi elles :", *(f"Ville, 202{i} : une reprise réussie." for i in range(3))])
    assert bold_openings(text).startswith("Voir le tableau des références. Parmi") and bold_openings(text).count("**") == 6


def test_a_title_set_apart_by_a_blank_line_opens_its_paragraph_too():
    text = "### Méthode\nMaintenance corrective\n\nNous trions chaque jour.\n\nÉcoconception (RGESN)\n\nNous mesurons.\n\nReprise\n\n1. Accès."
    assert bold_titles(text) == ("### Méthode\n**Maintenance corrective.** Nous trions chaque jour.\n\n"
                                 "**Écoconception (RGESN).** Nous mesurons.\n\n**Reprise**\n\n1. Accès.")


def test_french_issues_accept_certification_titles():
    assert french_issues("Thomas Leborgne, ISO 27001 Lead Implementer, appui RGPD.") == []
    assert french_issues("Le lead technique pilote les sprints.")


def test_a_closing_quote_after_an_accent_is_no_damaged_text():
    assert malformed_characters("Statut « terminé\u00a0» puis « livrée\u00a0»") == []
    assert malformed_characters("d\u00c3\u00a9lai")[0]["kind"] == "double_encoding"
