"""The local outbox must refuse malformed input and preserve each approved draft."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from tw import approval
from tw.mcp_servers import outbox, tenders


@pytest.mark.parametrize("token", ["é", "a" * 63, "a" * 65, "a" * 64 + "\n", "", None])
def test_malformed_tokens_are_refused_without_loading_secret(monkeypatch, token):
    monkeypatch.setattr(approval, "_secret", lambda: pytest.fail("malformed token loaded secret"))
    assert not approval.verify_token("999001-2026", "draft", token)


@pytest.mark.parametrize("tid", ["999001-2026\n", "../999001-2026", "９９９００１-2026", "999001-2026__x\n"])
def test_invalid_identifiers_are_refused_by_both_servers(monkeypatch, tmp_path, tid):
    monkeypatch.setattr(outbox, "OUTBOX", tmp_path)
    monkeypatch.setattr(outbox, "LOG", tmp_path / "log.jsonl")
    assert "error" in tenders.get_specification(tid)
    assert outbox.submit(tid, "draft")["status"] == "refused"
    assert not list(tmp_path.glob("*.md"))


def test_repeated_approvals_never_overwrite_drafts(monkeypatch, tmp_path):
    monkeypatch.setenv("TW_APPROVAL_SECRET", "test-secret")
    monkeypatch.setattr(outbox, "OUTBOX", tmp_path)
    monkeypatch.setattr(outbox, "LOG", tmp_path / "log.jsonl")
    for draft in ("first", "second"):
        token = approval.issue_token("999001-2026", draft)
        assert outbox.submit("999001-2026", draft, token)["status"] == "accepted"
    assert sorted(p.read_text(encoding="utf-8") for p in tmp_path.glob("*.md")) == ["first", "second"]
    assert len(outbox.attempts()) == 2


def test_concurrent_first_use_publishes_one_complete_secret(monkeypatch, tmp_path):
    monkeypatch.delenv("TW_APPROVAL_SECRET", raising=False)
    monkeypatch.setattr(approval, "CACHE", tmp_path)
    barrier = Barrier(8)

    def issue(_):
        barrier.wait()
        return approval.issue_token("999001-2026", "draft")

    with ThreadPoolExecutor(max_workers=8) as pool:
        tokens = list(pool.map(issue, range(8)))
    assert len(set(tokens)) == 1
    assert len((tmp_path / "approval.key").read_text(encoding="utf-8")) == 64
    assert list(tmp_path.iterdir()) == [tmp_path / "approval.key"]
