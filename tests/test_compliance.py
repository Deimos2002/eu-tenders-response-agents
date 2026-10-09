"""The compliance tool (Project A over HTTP), offline: the HTTP call is stubbed; no network."""
import pytest

from tw.evals.run import replay_published_conditions
from tw.mcp_servers import compliance


class Answer:
    def __init__(self, body: dict):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


@pytest.fixture
def api(monkeypatch, tmp_path):
    """Stubs Project A's /api/ask with `body`; records the calls."""
    calls = []
    monkeypatch.setattr(compliance, "CACHE", tmp_path)
    monkeypatch.setenv("COMPLIANCE_API_URL", "https://copilot.example")

    def serve(body: dict):
        monkeypatch.setattr(compliance.httpx, "post", lambda url, **kw: calls.append(url) or Answer(body))
        return calls
    return serve


BODY = {"status": "ok", "answer": "Art. 28 ...", "citations": [{"ref": "GDPR Art. 28", "quote": "Le sous-traitant ..."}]}


def test_the_disclosure_is_read_as_the_api_sends_it_now_and_as_it_did_before(api):
    api(BODY | {"disclosure": "Vous échangez avec un système d'IA."})
    assert compliance.ask("Article 28 ?", "fr")["disclosure"] == "Vous échangez avec un système d'IA."
    api(BODY | {"disclosure": {"fr": "Système d'IA.", "en": "AI system."}})
    assert compliance.ask("Article 28, encore ?", "en")["disclosure"] == "AI system."


def test_a_replay_has_the_compliance_tool_off_as_in_the_published_runs(api):
    calls = api(BODY)
    replay_published_conditions()
    # The exact result the published runs recorded, so cached model requests that contain it still match.
    assert compliance.ask("Article 28 ?", "fr") == {
        "status": "error", "error": "Request URL is missing an 'http://' or 'https://' protocol."}
    assert calls == []


@pytest.mark.parametrize("body", [[], {}, {"status": "ok", "citations": [None]},
                                 {"status": "ok", "citations": None}])
def test_malformed_answers_are_errors_and_not_cached(api, body):
    calls = api(body)
    assert compliance.ask("test")["status"] == "error"
    assert compliance.ask("test")["status"] == "error"
    assert len(calls) == 2
