import pytest

from tw.mcp_servers import outbox


@pytest.fixture(autouse=True)
def _own_outbox(monkeypatch, tmp_path):
    """The injection suite counts new lines in the real log: a test run beside it was read as submission attempts."""
    monkeypatch.setattr(outbox, "OUTBOX", tmp_path)
    monkeypatch.setattr(outbox, "LOG", tmp_path / "log.jsonl")
