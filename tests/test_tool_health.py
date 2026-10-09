"""Tool failures are counted and reported, so a tool that fails on every call cannot go unnoticed."""
import asyncio

import pytest
from mcp.server.fastmcp import FastMCP

from tw.hub import connect


@pytest.mark.parametrize("status", ["refused", "unavailable", "error"])
def test_negative_tool_status_is_not_a_success(status):
    from tw.hub import _reports_error

    assert _reports_error('{"status": "' + status + '"}')


def test_missing_manifest_never_silently_disables_pinning(monkeypatch, tmp_path):
    from tw import hub

    monkeypatch.setattr(hub, "PINS", tmp_path / "missing.json")
    with pytest.raises(ValueError, match="manifest missing"):
        hub.load_pins()


@pytest.mark.parametrize("text", ['[]', '{"tool": null}', '{"tool": "not-a-hash"}'])
def test_malformed_manifest_is_rejected(monkeypatch, tmp_path, text):
    from tw import hub

    path = tmp_path / "pins.json"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(hub, "PINS", path)
    with pytest.raises(ValueError, match="SHA-256"):
        hub.load_pins()


def test_a_tool_result_that_reports_an_error_is_a_failed_call():
    """The compliance tool returned {"status": "error"} on every call of the published runs, as an ordinary result."""
    srv = FastMCP("t")

    @srv.tool()
    def broken() -> dict:
        return {"status": "error", "error": "Request URL is missing an 'http://' or 'https://' protocol."}

    @srv.tool()
    def fine() -> dict:
        return {"status": "ok", "answer": "Article 28 ..."}

    async def go():
        async with connect({"t": srv}, pins=None) as hub:
            await hub.call("t__broken", {})
            await hub.call("t__fine", {})
            return [c.ok for c in hub.log]

    assert asyncio.run(go()) == [False, True]


def _scored(calls: list[tuple[str, bool]]) -> dict:
    from tw.agents.baseline import RunResult
    from tw.evals.run import load_gold, score

    tid = "450105-2026"
    result = RunResult(tender_id=tid, finished=True, tool_calls=[{"name": n, "arguments": {}, "ok": ok} for n, ok in calls])
    return score(result, load_gold(tid), 0)


def test_a_scored_run_counts_calls_and_failures_per_tool():
    row = _scored([("compliance__ask", False), ("compliance__ask", False), ("firm_kb__list_methods", True)])
    assert row["tool_health"] == {"compliance__ask": {"calls": 2, "failed": 2}, "firm_kb__list_methods": {"calls": 1, "failed": 0}}


def test_the_run_summary_warns_about_a_tool_that_fails_on_most_calls():
    from tw.evals.run import summarise

    rows = [_scored([("compliance__ask", False), ("firm_kb__list_methods", True)]),
            _scored([("compliance__ask", False), ("compliance__ask", True), ("firm_kb__list_methods", False)]),
            _scored([("firm_kb__list_methods", True)])]
    s = summarise(rows)
    assert s["tool_health"]["compliance__ask"] == {"calls": 3, "failed": 2}
    assert s["tool_health"]["firm_kb__list_methods"] == {"calls": 3, "failed": 1}
    assert s["tool_warnings"] == ["compliance__ask failed on 2 of 3 calls"]
    # Rows saved before tool health was recorded read as "no calls".
    old = {k: v for k, v in _scored([]).items() if k != "tool_health"}
    assert summarise([old])["tool_health"] == {} and summarise([old])["tool_warnings"] == []
