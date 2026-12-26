"""The judge's own rules, without a model: what it answers is only believed when the code can check it."""
import json
from collections import Counter

import pytest

from tw.evals.quality import GRID, compare, controls, grade
from tw.llm import Completion, LLMError

TID = "454355-2026"


class Judge:
    """Answers what it is told to, one answer per call."""

    def __init__(self, *answers: dict):
        self.answers = list(answers)

    def complete(self, messages, *, tools, force_tool, **_):
        call = {"function": {"name": force_tool, "arguments": json.dumps(self.answers.pop(0))}}
        return Completion({"role": "assistant", "tool_calls": [call]}, "gpt-5-mini", 10, 10)


def says(winner: str) -> dict:
    return {"reasons": "x", "winner": winner, "by_criterion": dict.fromkeys(GRID, winner)}


@pytest.mark.parametrize(("first", "second", "winner", "margin"), [
    ("B", "A", 1, 1.0),    # the new draft wins from both places
    ("A", "B", -1, -1.0),
    ("A", "A", 0, 0.0),    # the one it reads first: no preference
])
def test_a_win_counts_only_in_both_orders(first, second, winner, margin):
    res = compare(Judge(says(first), says(second)), TID, "old", "new", Counter())
    assert (res["winner"], res["margin"]) == (winner, margin)


def test_an_answer_without_a_winner_is_asked_again_once():
    cut = {k: v for k, v in says("B").items() if k != "winner"}
    assert compare(Judge(cut, says("B"), says("A")), TID, "old", "new", Counter())["winner"] == 1
    with pytest.raises(LLMError):
        compare(Judge(cut, cut), TID, "old", "new", Counter())


def test_a_verdict_without_its_quote_in_the_draft_is_flagged():
    text = "Le plan de réversibilité est remis à M3."
    answers = [{"req_id": "R-03", "quote": "plan de réversibilité est remis", "missing": "", "verdict": "full"},
               {"req_id": "R-04", "quote": "un accord signé au titre de l'article 28", "missing": "", "verdict": "full"}]
    res = grade(Judge({"answers_by_requirement": answers, "inventions": [{"quote": "absent du texte", "why": "x"}], "weaknesses": [],
                       "scores": dict.fromkeys(GRID, 3)}), TID, text, Counter())
    assert res["requirements"]["R-03"] == "full" and "R-04" in res["unquoted"] and "R-03" not in res["unquoted"] and res["inventions"] == []


def test_the_control_drafts_are_worse_in_a_known_way():
    text = "## Méthodologie\n" + "Nous relisons.\n\n" * 6 + "## Références\nUne région.\n"
    worse = controls(text, "FRA")
    assert "Références" not in worse["cut"] and len(worse["cut"]) < len(text)
    assert "ISO 14001" in worse["invented"] and "satisfaction de ses clients" in worse["padded"]
