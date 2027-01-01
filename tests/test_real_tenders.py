"""What real tender documents taught: they carry no R-xx labels, and some are longer than one request may be."""
import json

import pytest

from tw.agents import multi
from tw.qualify import bid_decision


class Reader:
    """Answers each reading with the next prepared extract."""
    model = "fake"

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def complete(self, messages, **_):
        self.asked.append(messages[-1]["content"])
        call = {"function": {"name": "submit_requirements", "arguments": json.dumps(self.answers.pop(0))}}
        return type("Completion", (), {"message": {"tool_calls": [call]}, "input_tokens": 1, "output_tokens": 1, "model": "fake", "latency_s": 0.0, "cached": False})()


def req(rid, text, **more):
    return {"id": rid, "text": text, "mandatory": True, "kind": "requirement"} | more


def test_a_requirement_the_buyer_numbered_differently_is_kept_under_a_free_number():
    got = multi.validate_requirements({"requirements": [req("R-C1", "DC1"), req("R-01", "Fortran"), req("7.1.2", "Turnover")]})["requirements"]
    assert [(r["id"], r["text"]) for r in got] == [("R-02", "DC1"), ("R-01", "Fortran"), ("R-03", "Turnover")]


def test_the_same_label_twice_is_a_repeat_unless_it_says_something_else():
    got = multi.validate_requirements({"requirements": [req("R-01", "ISO 27001"), req("R-01", "ISO 27001"), req("R-01", "HDS"), req("", " ")]})["requirements"]
    assert [(r["id"], r["text"]) for r in got] == [("R-01", "ISO 27001"), ("R-02", "HDS")]


def test_a_specification_too_long_for_one_request_is_read_in_parts(monkeypatch):
    monkeypatch.setattr(multi, "PART", 60)
    llm = Reader({"requirements": [req("R-01", "ISO 20000, lot 1")], "required_sections": [], "language": "FRA", "buyer": "SPF",
                  "context": "Workstations.", "scope": ["Helpdesk"]},
                 {"requirements": [req("R-01", "HDS, lot 2")], "required_sections": ["M\u00e9moire"], "language": "FRA", "context": "Servers.",
                  "scope": ["Helpdesk", "Servers"]})
    spec = "a" * 50 + "\n\n" + "b" * 50
    got = multi.read_specification(llm, multi.Usage(), spec)
    assert len(llm.asked) == 2 and "a" * 50 in llm.asked[0] and "b" * 50 in llm.asked[1] and "b" not in llm.asked[0].split("data):")[1]
    assert [(r["id"], r["text"]) for r in got["requirements"]] == [("R-01", "ISO 20000, lot 1"), ("R-02", "HDS, lot 2")]
    assert got["scope"] == ["Helpdesk", "Servers"] and got["buyer"] == "SPF" and got["context"] == "Workstations. Servers." and got["sections"] == ["M\u00e9moire"]


def test_a_text_without_breaks_is_still_cut(monkeypatch):
    monkeypatch.setattr(multi, "PART", 60)
    assert [len(p) for p in multi.in_parts("x" * 150)] == [60, 60, 30] and "".join(multi.in_parts("x" * 150)) == "x" * 150


@pytest.mark.parametrize("text,blocked", [
    ("Certifications requises pour le lot 1 : ISO 20000 et ISO 27001.", True),
    ("Certification requise : ISO 20000-1.", True),
    ("The tenderer holds ISO/IEC 20000 certification.", True),
    ("HDS obligatoire d\u00e8s lors que des donn\u00e9es de sant\u00e9 sont h\u00e9berg\u00e9es.", True),
    ("H\u00e9bergement sur une infrastructure qualifi\u00e9e SecNumCloud ou \u00e9quivalent.", True),
    ("Maintenir les certifications d\u00e9clar\u00e9es dans l'offre (par ex. ISO/IEC 27001, SecNumCloud le cas \u00e9ch\u00e9ant).", False),
    ("Respecter la politique de s\u00e9curit\u00e9 (RGPD, SecNumCloud lorsque applicable).", False),
    ("Provide audit reports on request, such as SecNumCloud reports.", False),
    ("Fournir les rapports de certification (ISO 27001, SecNumCloud, etc.) sur demande.", False),
    ("Montant estim\u00e9 : 20000 euros.", False),
    ("L'organisme est accr\u00e9dit\u00e9 COFRAC pour d\u00e9livrer la certification HDS.", False),
    ("R\u00e9aliser l'audit de certification HDS de l'h\u00f4pital en septembre 2027.", False),
    ("Chiffrer des formations sur les \u00e9volutions des r\u00e9f\u00e9rentiels ISO 27001 et HDS.", False),
    ("Apr\u00e8s un audit, le titulaire reste certifi\u00e9 HDS.", True),
    ("Rapports d'audit et h\u00e9bergement HDS.", True),
    ("Audit de certification HDS obligatoire de l'h\u00e9bergeur.", True)])
def test_only_a_certificate_the_buyer_insists_on_blocks_a_bid(text, blocked):
    found = bid_decision([{"id": "R-01", "text": text, "mandatory": True, "points": None}], [])["blockers"]
    assert bool(found) is blocked


def test_paperwork_is_left_out_unless_the_buyer_labelled_it():
    rows = {"requirements": [req("R-01", "Send it by 1 February", kind="admin"), req("R-02", "Fortran")]}
    assert [r["text"] for r in multi.validate_requirements(rows, labelled=False)["requirements"]] == ["Fortran"]
    assert [r["kind"] for r in multi.validate_requirements(rows)["requirements"]] == ["requirement", "requirement"]


def test_every_missing_certificate_is_named():
    text = "Certifications requises pour le lot 1 : ISO 20000, ISO 27001 et HDS."
    found = bid_decision([{"id": "R-08", "text": text, "mandatory": True, "points": None}], [])["blockers"]
    assert {b["detail"] for b in found} == {"The firm does not hold ISO/IEC 20000-1.", "The firm does not hold HDS (H\u00e9bergeur de Donn\u00e9es de Sant\u00e9)."}


def test_only_what_a_bidder_must_already_have_blocks_when_no_record_shows_it():
    """No record says how the buyer computes scores: that is no reason not to bid."""
    raw = {"requirements": [req("R-01", "Three SharePoint clients in three years", kind="condition"), req("R-02", "The score is computed so"),
                            req("R-03", "Hosting on SecNumCloud")]}
    evidence = [{"req_id": f"R-0{n}", "status": "gap", "note": "No record."} for n in (1, 2, 3)]
    real = bid_decision(multi.validate_requirements(raw, labelled=False)["requirements"], evidence)["blockers"]
    assert [(b["req_id"], b["kind"]) for b in real] == [("R-01", "requirement"), ("R-03", "certification")]
    labelled = multi.validate_requirements(raw)["requirements"]
    assert len(bid_decision(labelled, evidence)["blockers"]) == 3 and labelled[0]["kind"] == "requirement"


@pytest.mark.parametrize("labelled", [True, False])
def test_what_can_still_be_written_or_attached_never_blocks_a_bid(labelled):
    """How the firm uses AI, a third year of turnover: no record says it, and the bid manager can still add it. A certificate cannot be added."""
    reqs = multi.validate_requirements({"requirements": [req("R-01", "Describe how you use AI", kind="condition"), req("R-02", "A SharePoint project", kind="condition"),
                                                         req("R-03", "HDS certificate", kind="condition")]}, labelled)["requirements"]
    raw = [{"req_id": f"R-0{n}", "status": "gap", "evidence_ids": [], "lacks": lacks, "note": "No record."}
           for n, lacks in ((1, "only_to_write"), (2, "past_project"), (3, "only_to_write"))]
    evidence = multi.normalise_evidence(raw, reqs)
    assert [e["status"] for e in evidence] == ["partial", "gap", "gap"]
    assert [b["req_id"] for b in bid_decision(reqs, evidence)["blockers"]] == ["R-02", "R-03"]


def test_references_of_a_product_are_not_past_projects():
    """A vending machine with "24 healthy references" asks for snacks."""
    text = "Food machine: at least 24 healthy references."
    raw = {"requirements": [req("R-01", text), req("R-02", "At least 24 similar references", kind="condition")]}
    reqs = multi.validate_requirements(raw, labelled=False)["requirements"]
    assert [b["req_id"] for b in bid_decision(reqs, [])["blockers"]] == ["R-02"]


@pytest.mark.parametrize("text, blocks", [
    ("Le candidat doit disposer d'un certificat de signature \u00e9lectronique eIDAS.", False),
    ("The bid is signed with a qualified electronic signature certificate", False),
    ("Respecter le budget maximum de 19 000 \u20ac TTC par an.", False),
    ("Le profil propos\u00e9 doit d\u00e9tenir un dipl\u00f4me de niveau master en informatique.", False),
    ("Un juriste dipl\u00f4m\u00e9 avec 5 ans d'exp\u00e9rience.", True),
    ("Three projects on electronic signature services", True),
    ("Trois r\u00e9f\u00e9rences en hydrologie", True)])
def test_what_no_record_could_show_is_no_reason_not_to_bid(text, blocks):
    reqs = multi.validate_requirements({"requirements": [req("R-01", text, kind="condition")]}, labelled=False)["requirements"]
    evidence = multi.normalise_evidence([{"req_id": "R-01", "status": "gap", "evidence_ids": [], "lacks": "certificate"}], reqs)
    assert bool(bid_decision(reqs, evidence)["blockers"]) is blocks


def test_a_main_part_needs_a_past_project_not_only_methods_and_people():
    """The training method made coaching entrepreneurs, and a course on software law, the firm's own work."""
    item = {"item": "Coach entrepreneurs", "main": True, "who": "ours", "record_ids": ["MET-018", "CV-10"], "why": "Records show training."}
    got = multi.validate_fit({"items": [item, item | {"main": False}]})
    assert got["verdict"] == "outside" and [i["who"] for i in got["items"]] == ["nobody", "ours"]
    assert got["items"][0]["why"] == multi.NO_PROJECT and got["items"][0]["record_ids"] == []
    assert multi.validate_fit({"items": [item | {"record_ids": ["MET-001", "REF-001"]}]})["verdict"] == "core"


def test_what_is_main_is_settled_without_the_firm_s_records():
    """Asked together, the model called the small part the firm can do the main one, and the support desk a detail."""
    asked = []

    class Two:
        def complete(self, messages, tools, **_):
            name = tools[0]["function"]["name"]
            asked.append((name, messages[-1]["content"]))
            items = ([{"item": "Support desk", "main": True}, {"item": "Application support", "main": False}] if name == "submit_work" else
                     [{"number": 2, "who": "ours", "record_ids": ["REF-001"], "why": "TMA", "main": True}])
            call = {"function": {"name": name, "arguments": json.dumps({"items": items})}}
            return type("C", (), {"message": {"tool_calls": [call]}, "input_tokens": 1, "output_tokens": 1, "model": "fake", "latency_s": 0.0, "cached": False})()

    got = multi.judge_fit(Two(), multi.Usage(), {"scope": ["Desk", "Apps"]})
    assert [n for n, _ in asked] == ["submit_work", "submit_fit"] and "REF-001" not in asked[0][1] and "REF-001" in asked[1][1]
    assert got["verdict"] == "outside" and [(i["item"], i["main"], i["who"]) for i in got["items"]] == [
        ("Support desk", True, "nobody"), ("Application support", False, "ours")]
