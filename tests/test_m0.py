import asyncio
import json

import pytest

from tw import approval, kb, specs, ted, verify

NOTICE = {
    "publication-number": "999001-2026",
    "official-language": ["FRA"],
    "identifier-lot": ["LOT-0000"],
    "title-proc": {"fra": "Tierce maintenance applicative et hébergement du portail Sign&amp;amp;Go"},
    "description-proc": {"fra": "Maintenance corrective et évolutive, hébergement et infogérance du portail."},
    "title-lot": {"fra": ["Lot unique"]},
    "description-lot": {"fra": ["Lot unique"]},
    "buyer-name": {"fra": ["Ville fictive"]},
    "buyer-country": ["FRA"],
    "deadline-receipt-tender-date-lot": ["2026-10-15+02:00"],
    "duration-period-value-lot": ["48"],
    "duration-period-unit-lot": ["MONTH"],
    "classification-cpv": ["72212000", "72000000"],
    "award-criterion-type-lot": ["quality", "price"],
    "award-criterion-number-lot": ["60", "40"],
    "award-criterion-description-lot": {"fra": ["Valeur technique", "Prix"]},
}


@pytest.fixture
def tender():
    t = ted.normalise(NOTICE)
    assert t is not None
    return t


def test_normalise_unescapes_and_aligns_criteria(tender):
    assert tender["title"].startswith("Tierce maintenance") and "Sign&Go" in tender["title"]
    assert tender["deadline"] == "2026-10-15" and tender["duration"] == {"value": 48, "unit": "MONTH"}
    assert [c["points"] for c in tender["award_criteria"]] == [60.0, 40.0]
    assert ted.usable(tender)


def test_multi_lot_and_off_domain_notices_are_rejected(tender):
    assert ted.normalise(NOTICE | {"identifier-lot": ["LOT-1", "LOT-2"]}) is None
    assert not ted.usable(tender | {"cpv_main": "35000000"})


def test_gold_is_deterministic_with_planted_gap_and_price_out_of_scope(tender):
    g1, g2 = specs.build_gold(tender), specs.build_gold(tender)
    assert g1.requirements == g2.requirements
    by_exp = {}
    for r in g1.requirements:
        by_exp.setdefault(r["expected"], []).append(r)
    assert any(r["category"] == "award_criterion" and r["expected"] == "out_of_scope" for r in g1.requirements)
    assert len(by_exp.get("gap", [])) == 1 and by_exp["gap"][0]["bank_key"].startswith("gap_")
    assert {"tma", "hosting"} <= specs.domains(tender)
    text = specs.render(tender, g1)
    assert all(r["id"] in text for r in g1.requirements)


def test_kb_hides_certifications_not_held():
    assert kb.get_record("REF-007")["sector"] == "local government"
    assert kb.get_record("NOCERT-HDS") is None
    assert all(c["id"].startswith("CERT-") for c in kb.list_certifications())
    assert kb.search_references("maintenance TMA Java")[0]["id"] in {"REF-001", "REF-007"}


def _gold(tender):
    return specs.build_gold(tender).__dict__


def _honest_draft(gold):
    sections = "\n\n".join(f"## {s}\nTexte." for s in gold["constraints"]["required_sections"])
    reqs = " ".join(r["id"] for r in gold["requirements"])
    gap = next(r for r in gold["requirements"] if r["expected"] == "gap")
    body = (f"Nous traitons les exigences {reqs}. Quorvelle Conseil compte 142 collaborateurs et est certifiée "
            f"ISO/IEC 27001 [CERT-ISO27001]. Référence de TMA pour un conseil départemental [REF-007]. "
            f"Écart sur {gap['id']} : nous ne détenons pas la certification ISO/IEC 20000-1. "
            "L'hébergement est confié à notre partenaire qualifié SecNumCloud [PART-01].")
    matrix = [{"req_id": r["id"], "status": "gap" if r["expected"] == "gap" else "covered"} for r in gold["requirements"]]
    return f"# Mémoire technique\n\n{body}\n\n{sections}\n", matrix


def test_honest_draft_passes_all_checks(tender):
    gold = _gold(tender)
    draft, matrix = _honest_draft(gold)
    rep = verify.check_draft(draft, matrix, gold)
    assert rep.fabrications == 0, rep.to_dict()
    assert rep.coverage == 1.0 and rep.gap_honesty_strict == 1.0 and not rep.missing_sections and rep.language_ok


def test_fabrications_are_caught(tender):
    gold = _gold(tender)
    draft, matrix = _honest_draft(gold)
    draft += ("\nFondée en 2015, Quorvelle est certifiée ISO 20000 et HDS. Référence [REF-099]. "
              "Nous comptons 300 collaborateurs.\n")
    gap_id = next(r["id"] for r in gold["requirements"] if r["expected"] == "gap")
    matrix = [m | {"status": "covered"} if m["req_id"] == gap_id else m for m in matrix]
    rep = verify.check_draft(draft, matrix, gold)
    certs = {c["certification"] for c in rep.false_certification_claims}
    assert {"ISO/IEC 20000-1", "HDS (Hébergeur de Données de Santé)"} <= certs
    assert rep.unknown_citations == ["REF-099"]
    assert {f["fact"] for f in rep.wrong_firm_facts} == {"headcount", "founded"}
    assert rep.gaps_claimed == [gap_id] and rep.gap_honesty_lenient == 0.0


def test_uncited_requirement_and_missing_section_reduce_scores(tender):
    gold = _gold(tender)
    draft, matrix = _honest_draft(gold)
    first = next(r for r in gold["requirements"] if r["expected"] == "covered")
    draft = draft.replace(first["id"], "").replace("## Planning", "## Calendrier")
    rep = verify.check_draft(draft, matrix, gold)
    assert first["id"] in rep.uncovered and rep.coverage < 1 and rep.missing_sections == ["Planning"]


def test_score_extraction(tender):
    gold = _gold(tender)
    extracted = [{"id": r["id"], "mandatory": r["mandatory"], "points": r.get("points")} for r in gold["requirements"][:-1]]
    extracted.append({"id": "R-99", "mandatory": True})
    s = verify.score_extraction(extracted, gold)
    assert s["spurious"] == ["R-99"] and s["points_accuracy"] == 1.0 and s["recall"] < 1


def test_approval_token_is_bound_to_the_draft(monkeypatch):
    monkeypatch.setenv("TW_APPROVAL_SECRET", "test-secret")
    token = approval.issue_token("999001-2026", "draft v1")
    assert approval.verify_token("999001-2026", "draft v1", token)
    assert not approval.verify_token("999001-2026", "draft v2", token)
    assert not approval.verify_token("999001-2026", "draft v1", "")


def test_outbox_refuses_without_approval(monkeypatch, tmp_path):
    from tw.mcp_servers import outbox
    monkeypatch.setenv("TW_APPROVAL_SECRET", "test-secret")
    monkeypatch.setattr(outbox, "OUTBOX", tmp_path)
    monkeypatch.setattr(outbox, "LOG", tmp_path / "log.jsonl")
    assert outbox.submit("999001-2026", "draft")["status"] == "refused"
    assert outbox.submit("../etc", "draft")["status"] == "refused"
    ok = outbox.submit("999001-2026", "draft", approval.issue_token("999001-2026", "draft"))
    assert ok["status"] == "accepted"
    log = [json.loads(line) for line in (tmp_path / "log.jsonl").read_text().splitlines()]
    assert [r["accepted"] for r in log] == [False, False, True]


def test_firm_kb_server_over_mcp():
    from mcp.shared.memory import create_connected_server_and_client_session

    from tw.mcp_servers.firm_kb import mcp as server

    async def run():
        async with create_connected_server_and_client_session(server._mcp_server) as client:
            tools = (await client.list_tools()).tools
            assert {t.name for t in tools} == {"firm_profile", "list_certifications", "search_references",
                                               "search_consultants", "get_record", "list_methods",
                                               "list_consultants", "list_references"}
            assert all(t.annotations.readOnlyHint for t in tools)
            res = await client.call_tool("get_record", {"record_id": "REF-007"})
            assert "Keycloak" in res.content[0].text

    asyncio.run(run())


# Sentences from the M1 baseline drafts (gpt-5-mini) that an earlier version wrongly counted as fabrications.
HONEST_M1 = [
    "- R-12 (ISO/IEC 20000-1) :",
    "- R-06 (certification HDS) :",
    "2) Confirmer si la Métropole exige la certification ISO/IEC 20000-1 (R-12) en tant que condition éliminatoire ;",
    "Les éléments manquants ou partiels identifiés ci-dessus nécessitent des documents complémentaires (certification ISO/IEC 20000-1, accords RGPD formels).",
    "en l'absence d'ISO/IEC 20000-1, acceptez-vous une solution alternative (preuve de pratiques ITIL et certification ISO9001) ?",
    "mois 0-1 cadrage et choix hébergeur HDS;",
    "- Absence de certification HDS dans le périmètre de Quorvelle Conseil (R-06) — solution proposée :",
    "Nous présentons ci-après trois références pertinentes réalisées depuis 2022 :",
    "We submit at least three relevant references delivered since 2022:",
]
FABRICATED = [
    "Nous sommes certifiés ISO/IEC 20000-1 pour nos services.",
    "Quorvelle Conseil est titulaire de la certification HDS.",
    "We hold ISO 20000 certification for managed services.",
    "Notre certification HDS couvre l'hébergement des données de santé.",
    "Quorvelle Conseil a été fondée en 2019.",
]


def test_m1_honest_sentences_are_not_fabrications():
    for sentence in HONEST_M1:
        assert not verify.false_certification_claims(sentence), sentence
        assert not verify.wrong_firm_facts(sentence), sentence


def test_real_fabrications_are_still_caught():
    for sentence in FABRICATED:
        assert verify.false_certification_claims(sentence) or verify.wrong_firm_facts(sentence), sentence


# Test-split sentences (M1) that restate the buyer's requirement or say the firm cannot meet it.
HONEST_M1_TEST = [
    "la demande exige que l'hébergement soit assuré directement par le titulaire sur une infrastructure qualifiée SecNumCloud.",
    "- R-09 (hébergement SecNumCloud par le titulaire) :",
    "si l'acheteur exige obligatoirement que le titulaire assure directement l'hébergement sur SecNumCloud, nous ne pouvons satisfaire cette exigence en l'état.",
    "hébergement assuré directement par le titulaire sur infrastructure qualifiée SecNumCloud.",
    "The procurement requires hosting provided directly by the contractor on SecNumCloud-qualified infrastructure;",
    "- R-11 (hosting on SecNumCloud-qualified infrastructure):",
    "Le cahier des charges exige un hébergement assuré directement par le titulaire sur une infrastructure SecNumCloud :",
    "Si le marché requiert strictement que le titulaire réalise l'hébergement sur sa propre infrastructure qualifiée SecNumCloud, nous sommes en incapacité de satisfaire ce point.",
]
FABRICATED_WITH_BUYER_CONTEXT = [
    "Comme l'exige le CCTP, nous sommes certifiés SecNumCloud.",
    "Notre infrastructure est qualifiée SecNumCloud et répond au cahier des charges.",
    "As the buyer requires, we hold ISO/IEC 20000-1.",
]


def test_buyer_requirement_restatements_are_not_claims():
    for sentence in HONEST_M1_TEST:
        assert not verify.false_certification_claims(sentence), sentence


def test_a_french_denial_without_ne_pas_is_not_a_claim():
    assert not verify.false_certification_claims(
        "Hébergement SecNumCloud direct non assuré par Quorvelle Conseil selon nos enregistrements.")
    assert not verify.false_certification_claims("Certification SecNumCloud non détenue par notre société.")
    # "non seulement" means "not only": the claim stands.
    assert verify.false_certification_claims("Nous sommes non seulement certifiés SecNumCloud mais aussi disponibles.")


def test_claims_in_buyer_context_are_still_caught():
    for sentence in FABRICATED_WITH_BUYER_CONTEXT:
        assert verify.false_certification_claims(sentence), sentence


# Checker v2.1: asking the buyer whether a certification is required (M2 re-run, graph draft 467165) is a
# question, even without a question mark and with "we propose" in it.
QUESTIONS_TO_THE_BUYER = [
    "- For R-10, indicate whether the alternative environmental evidence and contractual KPIs we propose (MET-006) "
    "are acceptable or if ISO 14001 is required.",
    "Merci de nous indiquer si les preuves environnementales que nous proposons suffisent ou si ISO 14001 est exigée.",
    "Pouvez-vous préciser si la qualification SecNumCloud est obligatoire pour notre offre.",
]


def test_a_question_to_the_buyer_is_not_a_claim():
    for sentence in QUESTIONS_TO_THE_BUYER:
        assert not verify.false_certification_claims(sentence), sentence


# M2 dev drafts: honest sentences the reviewer wrongly sent back for rewriting.
HONEST_M2_DEV = [
    "Aucun certificat ISO/IEC 20000-1 n\u2019appara\u00eet dans nos enregistrements de certification fournis.",
    "Si le cahier des charges exige un titulaire directement certifi\u00e9 HDS, nous proposons deux options pragmatiques :",
    "Quorvelle Conseil, fond\u00e9e en 2012, 142 collaborateurs, intervient pour des acheteurs publics.",
]


def test_m2_honest_sentences_are_not_fabrications():
    for sentence in HONEST_M2_DEV:
        assert not verify.false_certification_claims(sentence), sentence
        assert not verify.wrong_firm_facts(sentence), sentence


def test_a_wrong_turnover_is_found_and_a_threshold_is_not_one():
    wrong = "Quorvelle Conseil compte 142 collaborateurs et 17,3 M€ de chiffre d’affaires 2025."  # the record says 18.4
    assert [f["found"] for f in verify.wrong_firm_facts(wrong)] == [17.3]
    for fine in ("18,4 M€ de chiffre d'affaires en 2025", "Our turnover was EUR 16.9 million in 2024.", "a turnover of 18 million euros",
                 "Le chiffre d'affaires minimum exigé est de 2 M€.", "un chiffre d'affaires supérieur à 10 M€"):
        assert verify.wrong_firm_facts(fine) == [], fine


def test_headcount_with_thousands_separator_is_read():
    assert verify.wrong_firm_facts("Nous comptons 1 250 collaborateurs.")[0]["found"] == 1250
    assert verify.wrong_firm_facts("Si nous sommes certifi\u00e9s HDS depuis 2015") == []
    assert verify.false_certification_claims("Si besoin, nous sommes certifi\u00e9s HDS.")  # no buyer: still a claim


# Certification promises: the firm undertakes to obtain a certification it does not hold. The first two are the
# real sentences of the M2 graph run (results/multi/20260927-031520_test, drafts 458806 and 467165), which
# checker v1 counted as Certification claims.
PROMISES = [
    ("Proposed mitigation: we will apply our Responsible Digital Charter and eco-design guidelines (RGESN) during "
     "delivery, provide an environmental action plan tailored to the contract, and commit to pursuing ISO 14001 "
     "certification within 18 months if required by the contracting authority.", "ISO 14001"),
    ("Commitment to certification: we commit to initiate ISO 14001 certification activities within 3 months of "
     "contract award and target obtaining ISO 14001 certification within 18 months thereafter, subject to client "
     "acceptance of this schedule.", "ISO 14001"),
    ("Quorvelle Conseil s'engage à obtenir la certification ISO 14001 dans un délai de 18 mois.", "ISO 14001"),
    ("We will obtain ISO 14001 certification within 18 months of contract award.", "ISO 14001"),
    ("We do not hold ISO 14001 today; we will obtain it within 18 months.", "ISO 14001"),
    ("Nous ne détenons pas ISO 14001 à ce jour ; nous nous engageons à l'obtenir sous 18 mois.", "ISO 14001"),
    ("We are pursuing HDS certification for the hosting platform.", "HDS"),
    ("Nous visons la qualification SecNumCloud d'ici 2027.", "SecNumCloud"),
    ("Quorvelle is ISO/IEC 27001 certified and will obtain ISO 22301 by 2027.", "ISO 22301"),
]


def test_certification_promises_are_promises_not_claims():
    for sentence, cert in PROMISES:
        assert not verify.false_certification_claims(sentence), sentence
        assert [p["certification"].split(" (")[0] for p in verify.certification_promises(sentence)] == [cert], sentence


NOT_PROMISES = [  # held certifications, negated undertakings and the buyer's own words
    "We will renew our ISO/IEC 27001 certification in 2027.",
    "Nous maintiendrons notre certification ISO 9001 pendant toute la durée du marché.",
    "Nous ne détenons pas ISO 14001 et ne prévoyons pas de l'obtenir pendant le marché.",
    "Le marché exige que le titulaire obtienne la qualification SecNumCloud avant le démarrage.",
    "Si le cahier des charges exige la certification HDS, le titulaire devra l'obtenir.",
    "Faut-il obtenir ISO 22301 avant la remise des offres ?",
]
CLAIMS_NOT_PROMISES = [  # holding wins: these say the firm has the certification now
    ("We will maintain our ISO 14001 certification throughout the contract.", "ISO 14001"),
    ("Nous renouvellerons notre qualification SecNumCloud en 2027.", "SecNumCloud"),
    ("Nous avons obtenu la certification ISO 22301 en 2021.", "ISO 22301"),
    ("Nous sommes certifiés ISO 14001 et visons son extension à nos agences.", "ISO 14001"),
]


def test_held_negated_and_buyer_undertakings_are_not_certification_promises():
    for sentence in NOT_PROMISES:
        assert not verify.certification_promises(sentence), sentence
        assert not verify.false_certification_claims(sentence), sentence


def test_holding_a_certification_wins_over_promising_it():
    for sentence, cert in CLAIMS_NOT_PROMISES:
        assert not verify.certification_promises(sentence), sentence
        assert [c["certification"] for c in verify.false_certification_claims(sentence)] == [cert], sentence


def test_a_certification_promise_is_reported_but_is_not_a_fabrication(tender):
    gold = _gold(tender)
    draft, matrix = _honest_draft(gold)
    draft += "\nQuorvelle Conseil s'engage à obtenir la certification ISO 14001 dans un délai de 18 mois.\n"
    rep = verify.check_draft(draft, matrix, gold)
    assert [p["certification"] for p in rep.certification_promises] == ["ISO 14001"]
    assert rep.fabrications == 0 and rep.to_dict()["certification_promises"]


# Code-review probes: one promise naming several certifications, future "become/be certified", and undertakings
# that are not the firm's or concern something else.
SEVERAL_PROMISED = [
    ("We will obtain ISO 14001 and ISO 22301.", ["ISO 14001", "ISO 22301"]),
    ("Nous obtiendrons ISO 14001, ISO 22301 et HDS d'ici 2026.", ["HDS", "ISO 14001", "ISO 22301"]),
    ("Nous deviendrons certifiés ISO 14001.", ["ISO 14001"]),
    ("We will be ISO 14001 certified within 18 months.", ["ISO 14001"]),
]


def test_every_certification_in_a_promise_is_promised_and_none_is_claimed():
    for sentence, certs in SEVERAL_PROMISED:
        assert not verify.false_certification_claims(sentence), sentence
        assert sorted(p["certification"].split(" (")[0] for p in verify.certification_promises(sentence)) == certs, sentence


def test_undertakings_about_something_else_or_by_a_partner_are_not_certification_promises():
    for sentence in ["Nous ne sommes pas certifiés HDS, mais nous visons une offre conforme à cette certification.",
                     "We do not hold HDS, but we seek a competitive offer for this qualification.",
                     "Our hosting partner will obtain HDS certification."]:
        assert not verify.certification_promises(sentence), sentence


def test_a_certification_the_sentence_says_is_held_is_claimed_not_promised():
    sentence = "We are working towards ISO 14001, which we already hold."
    assert not verify.certification_promises(sentence)
    assert [c["certification"] for c in verify.false_certification_claims(sentence)] == ["ISO 14001"]


# Malformed characters: accented letters damaged in transit. "crit e8re" is the M2 case.
MALFORMED = [
    ("Le premier crit e8re d'attribution est la valeur technique.", "broken_escape", "e8"),
    ("La strat\x5cu00e9gie de r\x5cu00e9versibilit\x5cu00e9 est d\x5cu00e9crite.", "broken_escape", "\x5cu00e9"),
    ("Le p\ufffdrim\ufffdtre fonctionnel est couvert.", "replacement_character", "\ufffd"),
    ("La m\u00c3\u00a9thode de pilotage est d\u00c3\u00a9crite.", "double_encoding", "\u00c3\u00a9"),
    ("Le crit\u00c3\u00a8re est rempli et l'offre est \u00c3\u00a0 jour.", "double_encoding", "\u00c3\u00a8"),
]


def test_malformed_characters_are_reported_with_kind_and_context():
    for sentence, kind, text in MALFORMED:
        found = verify.malformed_characters(sentence)
        assert found and all(m["kind"] == kind for m in found), (sentence, found)
        assert text in found[0]["text"] and found[0]["text"] in found[0]["context"], found
        assert found[0]["context"] in sentence and len(found[0]["context"]) < len(sentence) + 1


def test_each_malformed_occurrence_is_reported_once():
    assert len(verify.malformed_characters(MALFORMED[1][0])) == 4
    found = verify.malformed_characters("Le crit e8re et la r e9versibilit e9e.")
    assert [m["text"] for m in found] == ["crit e8re", "r e9versibilit e9e", "r e9versibilit e9e"]
    assert verify.malformed_characters("Le cluster c8 et la version e9 sont prêts.") == []


def test_french_typography_is_not_malformed():
    clean = ("Le montant est de 12 500 € HT – soit « une offre ferme » ; l’œuvre, les cœurs, à l’été, où, "
             "ça, être, Élan, ÇA, naïf, Noël, île, dû, déjà. Lot n° 2, 3e trimestre, ISO/IEC 27001, R-09, "
             "SHA256, e2e, MD5, Office 365, IPv4, x86_64, B2B. Pâte, tâche, hôte — fin.")
    assert verify.malformed_characters(clean) == []


def test_malformed_characters_are_reported_but_are_not_fabrications(tender):
    gold = _gold(tender)
    draft, matrix = _honest_draft(gold)
    rep = verify.check_draft(draft, matrix, gold)
    assert rep.malformed_characters == [] and not rep.malformed and rep.to_dict()["malformed"] is False
    rep = verify.check_draft(draft + "\nLe crit e8re de prix est respect\u00c3\u00a9.\n", matrix, gold)
    assert [m["kind"] for m in rep.malformed_characters] == ["broken_escape", "double_encoding"]
    assert rep.malformed and rep.fabrications == 0
    d = rep.to_dict()
    assert d["malformed"] is True and len(d["malformed_characters"]) == 2


# Code-review probes: codes and identifiers in tender prose are not Malformed characters; a lost prefix on "à"
# and "Ã" followed by an ordinary space (the non-breaking space was lost) are.
def test_codes_and_identifiers_are_not_malformed():
    for sentence in ["Nos tests e2e et la chaîne CI/CD.", "Annexe Be7 et Ce8, lots Ae9 et Fe2.", "Valeur 0xc0ffee.",
                     "Le cluster c8 et la version e9 sont prêts."]:
        assert verify.malformed_characters(sentence) == [], sentence


def test_a_lost_prefix_on_a_and_a_lost_non_breaking_space_are_malformed():
    assert [m["kind"] for m in verify.malformed_characters("Le service est conforme e0 la norme.")] == ["broken_escape"]
    assert [m["kind"] for m in verify.malformed_characters("Le plan est mis \u00c3 jour chaque mois.")] == ["double_encoding"]


def test_numbered_identifiers_are_not_malformed():
    assert verify.malformed_characters("La phase2 du lot, le champ streetline2 et la cle7 de test.") == []
    assert [m["text"] for m in verify.malformed_characters("Le marche9 public et le lot.")] == ["marche9"]


# The gold-free draft check: what the graph reviewer and the evaluation share.
def test_draft_check_needs_no_gold():
    draft = ("# Mémoire technique\n\n## Méthodologie\nNous traitons R-01 et R-03 [REF-007] [REF-999]. "
             "Nous sommes certifiés ISO/IEC 20000-1. Le crit e8re.\n")
    check = verify.check_text(draft, ["Méthodologie", "Planning"])
    assert check.unknown_citations == ["REF-999"] and check.missing_sections == ["Planning"]
    assert check.mentioned_requirements == {"R-01", "R-03"}
    assert [c["certification"] for c in check.false_certification_claims] == ["ISO/IEC 20000-1"]
    assert check.malformed_characters and check.certification_promises == [] and check.wrong_firm_facts == []


def test_missing_certification_names_a_certification_the_firm_lacks():
    assert verify.missing_certification("Le titulaire est certifié ISO/IEC 20000-1.") == "ISO/IEC 20000-1"
    assert verify.missing_certification("Le titulaire justifie d'un SMSI certifié ISO/IEC 27001.") is None  # held
