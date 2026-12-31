"""Review app against a real Postgres. Set TEST_DATABASE_URL to a disposable database; CI does."""
import os
import re
from collections import Counter
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from tw import present, web
from tw.agents.baseline import RunResult
from tw.buyer import leaks
from tw.llm import LLMError
from tw.mcp_servers import outbox

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")
TENDER = "450105-2026"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("TW_DAILY_LIVE_RUNS", "1")
    monkeypatch.setenv("TW_APPROVAL_SECRET", "test")
    monkeypatch.setattr(web, "load_dotenv", lambda: None)
    monkeypatch.setattr(web, "from_env", lambda: None)
    monkeypatch.setattr(outbox, "OUTBOX", tmp_path)
    monkeypatch.setattr(outbox, "LOG", tmp_path / "log.jsonl")
    with psycopg.connect(URL) as db:
        db.execute("DROP TABLE IF EXISTS bids")
    with TestClient(web.create_app()) as c:
        yield c


def open_review(client):
    r = client.post("/api/bids", json={"tender_id": TENDER})
    assert r.status_code == 201
    return r.json()


def test_every_recorded_run_opens_without_issues(client):
    found = client.get("/api/tenders").json()["tenders"]
    listed, claims = {t["id"]: t["coverage"] for t in found if t["recorded"]}, {t["id"]: t["claims"] for t in found}
    assert len(listed) == 24
    for tender_id, coverage in listed.items():
        bid = client.post("/api/bids", json={"tender_id": tender_id}).json()
        assert bid["status"] == "review" and bid["requirements"]
        # Wording the writer left after its last revision stays visible to the bid manager; nothing else may remain.
        assert all(i.startswith("Français à corriger") for i in bid["issues"]), (tender_id, bid["issues"])
        assert leaks(bid["buyer_draft"]) == []
        assert claims[tender_id] == len(bid["warnings"])
        assert coverage == Counter(r["status"] for r in bid["requirements"])


def test_edit_is_rechecked_and_private_to_its_review(client):
    mine, other = open_review(client), open_review(client)
    edited = client.put(f"/api/bids/{mine['id']}/draft", json={"draft": "We hold REF-999."}).json()
    assert any("REF-999" in i for i in edited["issues"])
    assert client.get(f"/api/bids/{other['id']}").json()["draft"] == other["draft"]


def test_approval_sends_exactly_the_buyer_version_shown_once(client, tmp_path):
    bid = open_review(client)
    text = bid["draft"].replace("## Matrice", "Final edit.\n\n## Matrice", 1)  # the matrix is regenerated for the buyer
    approved = client.post(f"/api/bids/{bid['id']}/approve", json={"draft": text}).json()
    assert approved["status"] == "approved" and "\nFinal edit.\n" in approved["buyer_draft"]
    assert [p.read_text(encoding="utf-8") for p in tmp_path.glob("*.md")] == [approved["buyer_draft"]]
    assert client.post(f"/api/bids/{bid['id']}/approve", json={"draft": text}).status_code == 409
    assert client.put(f"/api/bids/{bid['id']}/draft", json={"draft": "late"}).status_code == 409


def test_internal_ids_block_approval_and_export(client, tmp_path):
    bid = open_review(client)
    leaky = bid["draft"].replace("## Matrice", "Voir REF-001.\n\n## Matrice", 1)
    assert client.post(f"/api/bids/{bid['id']}/approve", json={"draft": leaky}).status_code == 409
    assert list(tmp_path.glob("*.md")) == []
    client.put(f"/api/bids/{bid['id']}/draft", json={"draft": leaky})
    assert client.get(f"/api/bids/{bid['id']}/export.docx").status_code == 409


def test_export_is_a_word_file_of_the_buyer_version(client):
    bid = open_review(client)
    r = client.get(f"/api/bids/{bid['id']}/export.docx")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert "wordprocessingml" in r.headers["content-type"]


def test_tenders_show_deadline_status_and_bids_the_decision(client):
    tenders = client.get("/api/tenders").json()["tenders"]
    assert all(t["deadline_status"] in ("open", "closed", "unknown") for t in tenders)
    bid = open_review(client)
    assert bid["decision"]["verdict"] == "no_go_unless_partner"
    assert [b["req_id"] for b in bid["decision"]["blockers"]] == ["R-12"]
    assert "20000" not in bid["buyer_draft"]


def test_the_list_names_what_blocks_each_tender(client):
    tenders = {t["id"]: t for t in client.get("/api/tenders").json()["tenders"]}
    assert Counter(b["label"] for t in tenders.values() for b in t["blockers"]) == {
        "SecNumCloud": 8, "ISO/IEC 20000-1": 3, "ISO 14001": 2, "24/7 security operations centre": 2, "HDS": 1}
    assert tenders["458806-2026"]["blockers"] == [
        {"label": "ISO 14001", "text": "The contractor is certified ISO 14001 (environmental management)."}]
    assert tenders["465096-2026"]["blockers"] == []


def test_a_review_says_in_plain_words_what_is_asked_answered_and_proven(client):
    bid = client.post("/api/bids", json={"tender_id": "458806-2026"}).json()
    by = {r["name"]: r for r in bid["requirements"]}
    refs = by["Similar past projects"]
    assert refs["passage"].startswith("|") and refs["passage"] in bid["draft"] and set(refs["evidence"]) >= {"REF-009", "REF-007"}
    assert bid["records"]["REF-009"]["name"] == "European Union agency, 2024"
    assert by["Criterion we can't see"]["status"] == "unclear"
    blocker = bid["decision"]["blockers"][0]
    asked = next(r["question"] for r in bid["requirements"] if r["id"] == blocker["req_id"])
    assert blocker["label"] == "ISO 14001" and "subcontractor" in asked and "ISO 14001" in asked
    assert "What is scored" in by["Criterion we can't see"]["question"] and refs["question"] == ""
    fit = bid["decision"]["fit"]
    assert fit["verdict"] == "partly" and all(r in bid["records"] for i in fit["items"] for r in i["record_ids"])


def test_every_answer_shown_is_a_passage_of_the_draft(client):
    for tender_id in web._recorded():
        bid = client.post("/api/bids", json={"tender_id": tender_id}).json()
        for r in bid["requirements"]:
            assert r["passage"] in bid["draft"] and r["name"], (tender_id, r["id"])
            if r["status"] == "covered":
                assert r["evidence"], (tender_id, r["id"])
                topic = present.TOPICS.get(r["name"])  # a named requirement shows a paragraph about it, not the last of its section
                assert not topic or topic.search(r["passage"]) or r["passage"].startswith("|"), (tender_id, r["name"], r["passage"][:80])
            assert r["name"] != "Other requirement", (tender_id, r["text"])


def test_an_answer_is_the_paragraph_about_it_not_the_one_that_lists_every_code(client):
    bid = client.post("/api/bids", json={"tender_id": "450105-2026"}).json()
    shown = {r["name"]: r["passage"] for r in bid["requirements"]}
    assert "éversibilité" in shown["Handover at the end"][:60] and "agile" in shown["Agile delivery"][:60]
    assert "environnement" not in shown["Application maintenance"][:80]
    assert next(p for n, p in shown.items() if n.startswith("Pertinence")) == ""  # the whole response answers it, no paragraph does


def test_a_review_is_kept_while_it_is_used(client):
    old, used = open_review(client), open_review(client)
    with psycopg.connect(URL) as db:
        db.execute("UPDATE bids SET created_at = now() - interval '8 days', used_at = now() - interval '8 days'")
    assert client.get(f"/api/bids/{used['id']}").status_code == 200  # opened again: it stays
    open_review(client)
    assert client.get(f"/api/bids/{used['id']}").status_code == 200 and client.get(f"/api/bids/{old['id']}").status_code == 404


def test_the_team_is_who_the_draft_names(client):
    bid = open_review(client)
    assert "Hélène Varnier" in bid["team"] and len(bid["team"]) == len(set(bid["team"]))
    assert client.put(f"/api/bids/{bid['id']}/draft", json={"draft": "Karim [CV-02]."}).json()["team"] == ["Karim Delaunoy"]


def test_text_typed_under_the_matrix_reaches_the_buyer(client):
    bid = client.post("/api/bids", json={"tender_id": TENDER}).json()
    saved = client.put(f"/api/bids/{bid['id']}/draft", json={"draft": bid["draft"] + "\n\nReviewed by hand.\n"}).json()
    assert "Reviewed by hand." in saved["buyer_draft"] and saved["draft"].count("Reviewed by hand.") == 1
    assert client.put(f"/api/bids/{bid['id']}/draft", json={"draft": bid["draft"]}).json()["draft"] == bid["draft"]


def test_a_partner_no_record_names_is_a_warning_until_it_is_edited_out(client):
    bid = open_review(client)
    before = bid["warnings"]
    draft = bid["draft"].replace("\n## ", "\nLe centre d'appel est assuré par notre prestataire d'exploitation.\n\n## ", 1)
    edited = client.put(f"/api/bids/{bid['id']}/draft", json={"draft": draft}).json()
    new = [w for w in edited["warnings"] if w not in before]
    assert len(new) == 1 and "prestataire d'exploitation" in new[0]["quote"] and new[0]["passage"] in draft and "No record" in new[0]["why"]
    assert client.put(f"/api/bids/{bid['id']}/draft", json={"draft": bid["draft"]}).json()["warnings"] == before


def test_a_main_part_nobody_can_do_is_named_but_a_certificate_is_not_work(client):
    lacking = {t["id"]: t["lacking"] for t in client.get("/api/tenders").json()["tenders"] if t["fit"] != "outside" and t["lacking"]}
    assert set(lacking) == {"450700-2026", "465827-2026", "476811-2026", "477231-2026"}  # not 450467: only a certificate is missing
    bid = client.post("/api/bids", json={"tender_id": "476811-2026"}).json()
    assert bid["lacking"] == lacking["476811-2026"] and "SaaS" in bid["lacking"][0]["item"] and bid["lacking"][0]["why"]


def test_reasons_name_records_instead_of_codes(client):
    for tender_id in web._recorded():
        bid = client.post("/api/bids", json={"tender_id": tender_id}).json()
        said = [t for i in bid["decision"]["fit"]["items"] for t in (i["item"], i["why"])] + [w["why"] for w in bid["warnings"]]
        for text in said:
            assert not re.search(r"\b(?:R|REF|CV|MET|CERT|PART)-[A-Z0-9]", text) and "()" not in text and "  " not in text, text


def test_a_recorded_tender_that_is_not_ours_has_no_draft_and_says_why(client):
    fits = {t["id"]: t["fit"] for t in client.get("/api/tenders").json()["tenders"]}
    outside = [i for i, f in fits.items() if f == "outside"]
    assert "468315-2026" in outside and "unknown" not in fits.values()
    for i in outside:
        bid = client.post("/api/bids", json={"tender_id": i}).json()
        assert bid["draft"] == "" and any(x["main"] and x["who"] == "nobody" and x["why"] for x in bid["decision"]["fit"]["items"])


def test_work_that_is_not_ours_comes_back_without_a_draft(client, monkeypatch):
    asked = []

    async def fake(tender_id, llm, draft_anyway):
        asked.append(draft_anyway)
        items = [{"item": "Radar maintenance", "main": True, "who": "nobody", "record_ids": [], "why": "No radar work in the records."}]
        run = web._recorded()[TENDER]
        return RunResult(tender_id=tender_id, finished=True, requirements=run["requirements"], matrix=run["matrix"], sections=run["sections"],
                         language="FRA", decision={"verdict": "go", "blockers": [], "fit": {"verdict": "outside", "items": items}})

    monkeypatch.setattr(web, "run_multi", fake)
    monkeypatch.setenv("TW_DAILY_LIVE_RUNS", "2")
    bid = client.post("/api/bids", json={"tender_id": TENDER, "live": True}).json()
    bid = client.get(f"/api/bids/{bid['id']}").json()
    assert bid["status"] == "review" and bid["draft"] == "" and bid["decision"]["fit"]["verdict"] == "outside" and bid["issues"] == []
    client.post("/api/bids", json={"tender_id": TENDER, "live": True, "draft_anyway": True})
    assert asked == [False, True]


def test_live_run_is_stored_and_capped(client, monkeypatch):
    recorded = web._recorded()[TENDER]

    async def fake(tender_id, llm, draft_anyway):
        return RunResult(tender_id=tender_id, finished=True, **recorded)

    monkeypatch.setattr(web, "run_multi", fake)
    bid = client.post("/api/bids", json={"tender_id": TENDER, "live": True}).json()
    assert bid["status"] == "running"
    assert client.get(f"/api/bids/{bid['id']}").json()["status"] == "review"
    assert client.post("/api/bids", json={"tender_id": TENDER, "live": True}).status_code == 429


def test_failed_live_run_is_reported(client, monkeypatch):
    async def fake(tender_id, llm, draft_anyway):
        raise LLMError("down")

    monkeypatch.setattr(web, "run_multi", fake)
    bid = client.post("/api/bids", json={"tender_id": TENDER, "live": True}).json()
    assert client.get(f"/api/bids/{bid['id']}").json()["status"] == "failed"


def test_bad_input(client):
    assert client.get(f"/api/bids/{uuid4()}").status_code == 404
    assert client.put(f"/api/bids/{uuid4()}/draft", json={"draft": "x"}).status_code == 404
    assert client.post("/api/bids", json={"tender_id": "../x"}).status_code == 404
    assert client.get("/api/records/SECRET").status_code == 404
    bid = open_review(client)
    for draft in ("", "  \n ", "a\x00b", "x" * 100_001):
        assert client.put(f"/api/bids/{bid['id']}/draft", json={"draft": draft}).status_code == 422
