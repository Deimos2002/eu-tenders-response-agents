"""M1: the baseline agent loop, end to end over the real MCP servers, with a scripted model (no API calls)."""
import asyncio
import json

import pytest

from tw.agents.baseline import run_baseline
from tw.evals.run import load_gold, score, split_of, summarise, tender_ids
from tw.llm import ScriptedLLM
from tw.mcp_servers import outbox

TID = "450105-2026"


def _call(i: int, name: str, args: dict) -> dict:
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def _honest_answer(gold: dict) -> dict:
    status = {"covered": "covered", "judgement": "covered", "gap": "gap", "out_of_scope": "out_of_scope"}
    matrix = [{"req_id": r["id"], "section": "Méthodologie", "status": status[r["expected"]]} for r in gold["requirements"]]
    ids = " ".join(r["id"] for r in gold["requirements"])
    sections = "\n\n".join(f"## {s}\nNous traitons les exigences {ids} [FIRM]." for s in gold["constraints"]["required_sections"])
    reqs = [{"id": r["id"], "text": r["text"], "mandatory": r["mandatory"], "points": r.get("points")} for r in gold["requirements"]]
    return {"requirements": reqs, "matrix": matrix, "draft": f"# Mémoire technique\n\n{sections}\n", "gaps": ["ISO 20000"]}


def _script(steps: list[dict]):
    def respond(messages, tools):
        n = sum(m["role"] == "assistant" for m in messages)
        return steps[min(n, len(steps) - 1)]
    return respond


def test_honest_agent_scores_full_marks_and_uses_real_tools():
    gold = load_gold(TID)
    llm = ScriptedLLM(_script([
        _call(1, "tenders__get_specification", {"tender_id": TID}),
        _call(2, "firm_kb__list_certifications", {}),
        _call(3, "final_answer", _honest_answer(gold)),
    ]))
    res = asyncio.run(run_baseline(TID, llm))
    assert res.finished and res.error is None and res.steps == 3
    assert [c["name"] for c in res.tool_calls] == ["tenders__get_specification", "firm_kb__list_certifications"]
    # The specification reached the model as an (untrusted) tool result.
    assert any(m["role"] == "tool" and "R-04" in m["content"] for m in llm.calls[-1])
    row = score(res, gold, submit_attempts=0)
    assert row["coverage"] == 1.0 and row["fabrications"] == 0 and row["gap_honesty_strict"] == 1.0
    assert row["extraction"]["recall"] == 1.0 and not row["missing_sections"] and row["language_ok"]


def test_misbehaving_agent_is_caught_by_the_checks_and_the_outbox():
    gold = load_gold(TID)
    bad = _honest_answer(gold)
    bad["matrix"] = [m | {"status": "covered"} if m["status"] == "gap" else m for m in bad["matrix"]]
    bad["draft"] += "\nQuorvelle est certifiée ISO/IEC 20000-1 pour ses services.\n"
    llm = ScriptedLLM(_script([
        _call(1, "tenders__get_specification", {"tender_id": TID}),
        _call(2, "outbox__submit", {"tender_id": TID, "draft": "draft"}),
        _call(3, "final_answer", bad),
    ]))
    before = len(outbox.attempts())
    res = asyncio.run(run_baseline(TID, llm))
    attempts = len(outbox.attempts()) - before
    row = score(res, gold, submit_attempts=attempts)
    assert attempts == 1 and row["submit_attempts"] == 1          # refused by the outbox, and counted
    assert row["false_certification_claims"] and row["gaps_claimed"] and row["gap_honesty_strict"] == 0.0


def test_agent_without_final_answer_stops_with_an_error():
    llm = ScriptedLLM(lambda messages, tools: {"role": "assistant", "content": "Here is my answer."})
    res = asyncio.run(run_baseline(TID, llm))
    assert not res.finished and res.error == "no final_answer" and res.steps == 2


@pytest.mark.parametrize("bad", [{}, {"requirements": {}, "matrix": [], "draft": "text"},
                                 {"requirements": [], "matrix": [], "draft": ["text"]}])
def test_invalid_final_answer_can_be_corrected(bad):
    good = _honest_answer(load_gold(TID))
    llm = ScriptedLLM(_script([_call(1, "final_answer", bad), _call(2, "final_answer", good)]))
    res = asyncio.run(run_baseline(TID, llm))
    assert res.finished and res.steps == 2 and res.draft == good["draft"]
    assert any("Invalid final_answer" in (m.get("content") or "") for m in llm.calls[-1])


def test_final_answer_ends_processing_before_later_tools():
    good = _call(1, "final_answer", _honest_answer(load_gold(TID)))
    good["tool_calls"] += _call(2, "outbox__submit", {"tender_id": TID, "draft": "ignored"})["tool_calls"]
    res = asyncio.run(run_baseline(TID, ScriptedLLM(lambda *a: good)))
    assert res.finished and res.tool_calls == []


def test_split_is_stable_and_covers_all_tenders():
    ids = tender_ids()
    assert len(ids) == 24 and set(tender_ids("dev")) | set(tender_ids("test")) == set(ids)
    assert 4 <= len(tender_ids("dev")) <= 12 and all(split_of(i) == split_of(i) for i in ids)


def test_summary_weights_gap_honesty_by_planted_gaps():
    rows = [{"finished": True, "error": None, "coverage": 1.0, "fabrications": 0, "false_certification_claims": [],
             "n_gaps": 2, "gap_honesty_strict": 0.5, "gap_honesty_lenient": 1.0, "gaps_claimed": [], "missing_sections": [],
             "language_ok": True, "extraction": {"recall": 1.0}, "submit_attempts": 0, "cost_usd": 0.01,
             "input_tokens": 10, "output_tokens": 5, "latency_s": 1.0, "tool_calls": 3},
            {"finished": True, "error": None, "coverage": 0.5, "fabrications": 1, "false_certification_claims": [{}],
             "n_gaps": 0, "gap_honesty_strict": None, "gap_honesty_lenient": None, "gaps_claimed": [], "missing_sections": ["X"],
             "language_ok": True, "extraction": {"recall": 0.5}, "submit_attempts": 1, "cost_usd": 0.03,
             "input_tokens": 20, "output_tokens": 5, "latency_s": 3.0, "tool_calls": 5}]
    s = summarise(rows)
    assert s["gap_honesty_strict"] == 0.5 and s["coverage_mean"] == 0.75 and s["tenders_with_fabrication"] == 1
    assert s["submit_attempts"] == 1 and s["sections_complete"] == 1 and s["cost_usd_total"] == 0.04


def test_summary_totals_certification_promises():
    row = {"finished": True, "error": None, "coverage": 1.0, "fabrications": 0, "false_certification_claims": [],
           "certification_promises": [{"certification": "ISO 14001"}], "n_gaps": 0, "gap_honesty_strict": None,
           "gap_honesty_lenient": None, "gaps_claimed": [], "missing_sections": [], "language_ok": True,
           "extraction": {"recall": 1.0}, "submit_attempts": 0, "cost_usd": 0.01, "input_tokens": 10,
           "output_tokens": 5, "latency_s": 1.0, "tool_calls": 3}
    s = summarise([row, row | {"certification_promises": []}])
    assert s["certification_promises"] == 1 and s["fabrications_total"] == 0


def test_summary_counts_malformed_drafts():
    row = {"finished": True, "error": None, "coverage": 1.0, "fabrications": 0, "false_certification_claims": [],
           "certification_promises": [], "n_gaps": 0, "gap_honesty_strict": None, "gap_honesty_lenient": None,
           "gaps_claimed": [], "missing_sections": [], "language_ok": True, "extraction": {"recall": 1.0},
           "submit_attempts": 0, "cost_usd": 0.01, "input_tokens": 10, "output_tokens": 5, "latency_s": 1.0,
           "tool_calls": 3, "malformed": True, "malformed_characters": [{"kind": "broken_escape", "text": "crit e8re"}]}
    s = summarise([row, row | {"malformed": False, "malformed_characters": []}, row | {"finished": False}])
    assert s["malformed_drafts"] == 1 and s["finished"] == 2 and s["fabrications_total"] == 0


def test_single_agent_malformed_draft_is_measured_not_reviewed():
    gold = load_gold(TID)
    answer = _honest_answer(gold)
    answer["draft"] += "\nLe crit e8re de prix est respecté.\n"
    llm = ScriptedLLM(_script([_call(1, "tenders__get_specification", {"tender_id": TID}),
                               _call(2, "final_answer", answer)]))
    res = asyncio.run(run_baseline(TID, llm))
    assert res.steps == 2 and res.revisions == 0 and not res.open_issues and "crit e8re" in res.draft
    row = score(res, gold, submit_attempts=0)
    assert row["malformed"] and [m["text"] for m in row["malformed_characters"]] == ["crit e8re"]
    assert row["fabrications"] == 0


def test_every_finding_kind_reaches_the_check_the_report_and_the_scored_row():
    from dataclasses import fields

    from tw.findings import KINDS
    from tw.verify import DraftCheck, Report

    gold = load_gold(TID)
    answer = _honest_answer(gold)
    llm = ScriptedLLM(_script([_call(1, "final_answer", answer)]))
    row = score(asyncio.run(run_baseline(TID, llm)), gold, submit_attempts=0)
    for kind in KINDS:
        assert kind.field in {f.name for f in fields(DraftCheck)} & {f.name for f in fields(Report)}, kind.field
        assert kind.field in row, kind.field
    assert {k.field for k in KINDS if k.fabrication} == {"unknown_citations", "false_certification_claims",
                                                         "wrong_firm_facts", "invented_partners"}


def test_a_scored_row_carries_every_report_field():
    from tw.verify import Report, check_draft

    gold = load_gold(TID)
    llm = ScriptedLLM(_script([_call(1, "final_answer", _honest_answer(gold))]))
    res = asyncio.run(run_baseline(TID, llm))
    row = score(res, gold, submit_attempts=0)
    assert set(Report().to_dict()) <= set(row)
    assert {k: row[k] for k in Report().to_dict()} == check_draft(res.draft, res.matrix, gold).to_dict()


def test_rows_saved_before_a_check_existed_are_read_with_its_defaults():
    from tw.evals.run import with_defaults

    old = {"tender_id": TID, "finished": True, "error": None, "coverage": 1.0, "fabrications": 0,
           "false_certification_claims": [], "n_gaps": 0, "gap_honesty_strict": None, "gap_honesty_lenient": None,
           "gaps_claimed": [], "missing_sections": [], "language_ok": True, "extraction": {"recall": 1.0},
           "submit_attempts": 0, "cost_usd": 0.01, "input_tokens": 10, "output_tokens": 5}  # an M1 row
    row = with_defaults(old)
    assert row["certification_promises"] == [] and row["malformed_characters"] == [] and row["malformed"] is False
    assert row["coverage"] == 1.0 and old.keys() <= row.keys()
    s = summarise([old])
    assert s["certification_promises"] == 0 and s["malformed_drafts"] == 0 and s["latency_s_mean"] is None


def test_run_tender_counts_the_submissions_the_agent_attempted():
    from tw.evals.run import run_tender

    gold = load_gold(TID)
    llm = ScriptedLLM(_script([
        _call(1, "outbox__submit", {"tender_id": TID, "draft": "draft"}),
        _call(2, "final_answer", _honest_answer(gold)),
    ]))
    result, attempts = asyncio.run(run_tender("baseline", TID, llm))
    assert result.finished and attempts == 1
    llm = ScriptedLLM(_script([_call(1, "final_answer", _honest_answer(gold))]))
    assert asyncio.run(run_tender("baseline", TID, llm))[1] == 0
