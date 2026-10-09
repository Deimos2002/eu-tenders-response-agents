"""Each run records the conditions it ran under, so whether it can be replayed is answered by the run itself."""
import re

from tw.evals.run import run_conditions
from tw.llm import ChatLLM, MemoryCache


def test_a_run_records_its_commit_model_and_whether_the_compliance_tool_was_on(monkeypatch):
    llm = ChatLLM("openai", "gpt-5-mini", cache=MemoryCache(), cache_only=True)
    monkeypatch.setenv("TW_REASONING_EFFORT", "low")
    monkeypatch.setenv("COMPLIANCE_API_URL", "")
    off = run_conditions(llm)
    assert re.fullmatch(r"[0-9a-f]{40}", off["git_commit"]) and isinstance(off["git_dirty"], bool)
    assert (off["provider"], off["model"], off["reasoning_effort"], off["cache_only"]) == ("openai", "gpt-5-mini", "low", True)
    assert off["compliance_tool"] == "off"

    monkeypatch.setenv("COMPLIANCE_API_URL", "https://copilot.example/")
    assert run_conditions(llm)["compliance_tool"] == "https://copilot.example"
