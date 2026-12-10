"""Review app against a real Postgres. Set TEST_DATABASE_URL to a disposable database; CI does."""
import os
from collections import Counter
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from tw import web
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
    listed = {t["id"]: t["coverage"] for t in client.get("/api/tenders").json()["tenders"] if t["recorded"]}
    assert len(listed) == 24
    for tender_id, coverage in listed.items():
        bid = client.post("/api/bids", json={"tender_id": tender_id}).json()
        assert bid["status"] == "review" and bid["requirements"]
        # Wording the writer left after its last revision stays visible to the bid manager; nothing else may remain.
        assert all(i.startswith("Français à corriger") for i in bid["issues"]), (tender_id, bid["issues"])
        assert leaks(bid["buyer_draft"]) == []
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


def test_live_run_is_stored_and_capped(client, monkeypatch):
    recorded = web._recorded()[TENDER]

    async def fake(tender_id, llm):
        return RunResult(tender_id=tender_id, finished=True, **recorded)

    monkeypatch.setattr(web, "run_multi", fake)
    bid = client.post("/api/bids", json={"tender_id": TENDER, "live": True}).json()
    assert bid["status"] == "running"
    assert client.get(f"/api/bids/{bid['id']}").json()["status"] == "review"
    assert client.post("/api/bids", json={"tender_id": TENDER, "live": True}).status_code == 429


def test_failed_live_run_is_reported(client, monkeypatch):
    async def fake(tender_id, llm):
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
