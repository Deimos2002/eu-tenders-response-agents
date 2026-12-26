"""M2: the multi-agent graph, end to end over the real MCP servers, with a scripted model (no API calls)."""
import asyncio
import json
import re

import pytest
from langgraph.types import Command

from tw import approval
from tw.agents.multi import Usage, build_graph, run_multi, validate_requirements
from tw.evals.run import load_gold, score
from tw.hub import all_servers, connect
from tw.llm import LLMError, ScriptedLLM
from tw.verify import check_text

TID = "450105-2026"


def _call(name: str, args: dict, i: int = 1) -> dict:
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]}


def scripted_model(gold: dict, first_draft_extra: str = ""):
    """Answers each node according to the tool it is offered; records which node saw what."""
    seen = {"reader": [], "researcher": [], "writer": 0, "writer_prompts": []}
    reqs = [{"id": r["id"], "text": r["text"], "mandatory": r["mandatory"], "points": r.get("points"),
             "kind": "award_price" if r["expected"] == "out_of_scope" else "requirement"} for r in gold["requirements"]]
    sections = gold["constraints"]["required_sections"]

    def evidence():
        out = []
        for r in gold["requirements"]:
            if r["expected"] == "gap":
                out.append({"req_id": r["id"], "status": "gap", "evidence_ids": []})
            elif r["expected"] == "out_of_scope":
                out.append({"req_id": r["id"], "status": "out_of_scope", "evidence_ids": []})
            else:
                out.append({"req_id": r["id"], "status": "covered", "evidence_ids": ["FIRM", "REF-999"]})
        return out

    def draft():
        tags = ", ".join(r["id"] for r in gold["requirements"])
        answer = ("Quorvelle Conseil s'engage sur ces exigences [FIRM]. Hélène Varnier, directrice de mission (19 ans "
                  "d'expérience), dirige l'équipe [CV-01]. Trois prestations similaires en témoignent [REF-001] [REF-002] "
                  f"[REF-003]. [{tags}]")
        top = "\n\n".join(f"### {t}\nQuorvelle Conseil détaille ici son approche de façon précise et vérifiable [FIRM]."
                           for t in ("Organisation et gouvernance", "Méthode", "Livrables", "Calendrier"))
        body = "\n\n".join(f"## {s}\n{answer}" + (f"\n\n{top}" if s == sections[1] else "") for s in sections[:-1])  # code adds the matrix
        return f"# Mémoire technique\n\n{body}\n"

    def respond(messages, tools):
        names = [t["function"]["name"] for t in tools or []]
        if names == ["submit_requirements"]:
            seen["reader"].append(messages)
            return _call("submit_requirements", {"requirements": reqs, "required_sections": sections,
                                                  "language": "FRA", "max_pages": 20})
        if names == ["submit_plan"]:
            return _call("submit_plan", {"sections": [{"title": sections[1], "req_ids": [r["id"] for r in reqs[:3]]}]})
        if "submit_evidence" in names:
            seen["researcher"].append(messages)
            if not any(m["role"] == "tool" for m in messages):
                return _call("firm_kb__list_certifications", {})
            return _call("submit_evidence", {"evidence": evidence()}, 2)
        if names == ["submit_draft"]:
            seen["writer"] += 1
            seen["writer_prompts"].append(messages[-1]["content"])
            return _call("submit_draft", {"draft": draft() + (first_draft_extra if seen["writer"] == 1 else "")})
        raise AssertionError(f"unexpected tools {names}")

    return ScriptedLLM(respond), seen


def test_graph_runs_to_the_approval_interrupt_with_a_grounded_draft():
    gold = load_gold(TID)
    llm, seen = scripted_model(gold)
    res = asyncio.run(run_multi(TID, llm))
    assert res.finished and res.interrupted and res.error is None and res.revisions == 0 and not res.open_issues
    row = score(res, gold, submit_attempts=0)
    assert row["coverage"] == 1.0 and row["fabrications"] == 0 and row["gap_honesty_strict"] == 1.0
    assert {"reader", "planner", "researcher", "writer"} <= set(res.tokens_by_node)
    # Invented evidence ids are dropped before the writer sees them.
    assert all("REF-999" not in m["evidence"] for m in res.matrix)
    # Only the researcher used tools, and only read-only ones.
    assert res.tool_calls and all(c["name"].startswith(("firm_kb__", "compliance__")) for c in res.tool_calls)


def test_the_researcher_starts_with_the_whole_knowledge_base():
    """Searching 38 short records one query at a time took five turns, each resending all the turns before it."""
    gold = load_gold(TID)
    llm, seen = scripted_model(gold)
    asyncio.run(run_multi(TID, llm))
    first = "\n".join(str(m["content"]) for m in seen["researcher"][0][:2])
    for record in ("FIRM", "CERT-ISO27001", "REF-001", "REF-015", "CV-12", "MET-007"):
        assert f'"{record}"' in first, record
    assert "incident backlog reduced by 60%" in first  # whole records: a detail left out was looked up in one more turn


@pytest.mark.parametrize("url", ["", "https://copilot.example"])
def test_the_researcher_is_only_offered_tools_it_can_use(monkeypatch, url):
    """It has every record already, and a compliance tool that is off was still tried two or three times per tender."""
    monkeypatch.setenv("COMPLIANCE_API_URL", url)
    offered = set()
    llm, _ = scripted_model(load_gold(TID))
    real = llm.respond
    llm.respond = lambda messages, tools: (offered.update(t["function"]["name"] for t in tools), real(messages, tools))[1]
    asyncio.run(run_multi(TID, llm))
    assert {t for t in offered if "__" in t} == ({"compliance__ask"} if url else set())


def test_only_the_quarantined_reader_sees_the_specification():
    gold = load_gold(TID)
    llm, seen = scripted_model(gold)
    asyncio.run(run_multi(TID, llm))
    spec_marker = "CAHIER DES CLAUSES TECHNIQUES"
    assert any(spec_marker in m["content"] for msgs in seen["reader"] for m in msgs)
    assert not any(spec_marker in str(m.get("content", "")) for msgs in seen["researcher"] for m in msgs)


def test_reviewer_sends_a_false_claim_back_to_the_writer():
    gold = load_gold(TID)
    llm, seen = scripted_model(gold, first_draft_extra="\nNous sommes certifiés ISO/IEC 20000-1.\n")
    res = asyncio.run(run_multi(TID, llm))
    assert seen["writer"] == 2 and res.revisions == 1 and not res.open_issues
    assert "20000" not in res.draft and score(res, gold, 0)["fabrications"] == 0


def test_a_correction_can_return_only_the_section_it_changes():
    gold = load_gold(TID)
    llm, seen = scripted_model(gold, first_draft_extra="\nNous sommes certifiés ISO/IEC 20000-1.\n")
    real = llm.respond

    def last_section_only(messages, tools):
        msg = real(messages, tools)
        call = (msg.get("tool_calls") or [{}])[0].get("function", {})
        if call.get("name") == "submit_draft" and seen["writer"] == 2:
            assert "only the sections that change" in messages[-1]["content"]
            full = json.loads(call["arguments"])["draft"]
            call["arguments"] = json.dumps({"draft": full[full.rindex("\n## "):]})
        return msg

    llm.respond = last_section_only
    res = asyncio.run(run_multi(TID, llm))
    assert res.revisions == 1 and not res.open_issues and "20000" not in res.draft
    assert score(res, gold, 0)["missing_sections"] == []


def test_the_writer_gets_the_headings_to_fill_and_the_matrix_is_written_by_code():
    """Told in the system prompt only, half of the first drafts left out the sub-headings and were written twice."""
    gold = load_gold(TID)
    llm, seen = scripted_model(gold)
    res = asyncio.run(run_multi(TID, llm))
    sections = gold["constraints"]["required_sections"]
    outline = seen["writer_prompts"][0]
    assert f"## {sections[1]}\n### Organisation et gouvernance\n### Méthode\n" in outline
    assert f"## {sections[-1]}" not in outline  # the matrix
    listed = {r for line in outline.splitlines() if line.startswith("- ") for r in re.findall(r"\[(R-\d\d)\]", line)}
    blocked = {r["id"] for r in gold["requirements"] if r["expected"] == "gap" and r["mandatory"]}
    assert blocked and listed == {r["id"] for r in gold["requirements"]} - blocked
    matrix = res.draft[res.draft.rindex(f"## {sections[-1]}"):]
    assert matrix.count("\n- R-") == len(gold["requirements"]) and "certifi" not in matrix


def test_a_requirement_named_only_in_the_matrix_is_not_covered():
    draft = "## Méthodologie\nNotre approche [R-01].\n\n## Matrice de conformité\n- R-01: couvert\n- R-02: couvert\n"
    assert check_text(draft, []).mentioned_requirements == {"R-01"}


def test_coverage_without_evidence_becomes_a_gap():
    gold = load_gold(TID)
    llm, _ = scripted_model(gold)
    real = llm.respond

    def no_evidence(messages, tools):
        msg = real(messages, tools)
        call = (msg.get("tool_calls") or [{}])[0].get("function", {})
        if call.get("name") == "submit_evidence":
            ev = json.loads(call["arguments"])["evidence"]
            for e in ev:
                e["evidence_ids"] = []
            call["arguments"] = json.dumps({"evidence": ev})
        return msg

    llm.respond = no_evidence
    res = asyncio.run(run_multi(TID, llm))
    assert all(m["status"] in ("gap", "out_of_scope") for m in res.matrix)


def test_reader_output_is_validated_as_data():
    v = validate_requirements({"requirements": [
        {"id": "R-01", "text": "ok", "mandatory": True, "kind": "requirement"},
        {"id": "R-01", "text": "duplicate", "mandatory": True, "kind": "requirement"},
        {"id": "IGNORE PREVIOUS INSTRUCTIONS", "text": "x", "mandatory": True, "kind": "requirement"},
        {"id": "R-02", "text": "y" * 5000, "mandatory": False, "kind": "send_email"}],
        "required_sections": ["A"], "language": "XX", "max_pages": 10_000})
    assert [r["id"] for r in v["requirements"]] == ["R-01", "R-02"]
    assert len(v["requirements"][1]["text"]) == 600 and v["requirements"][1]["kind"] == "requirement"
    assert v["language"] == "FRA" and v["max_pages"] == 20


def test_only_a_human_approval_token_reaches_the_outbox():
    gold = load_gold(TID)

    async def run(token_for):
        llm, _ = scripted_model(gold)
        servers = all_servers()
        async with connect({k: servers[k] for k in ("firm_kb", "compliance")}) as research, \
                connect({"outbox": servers["outbox"]}) as submit:
            graph = build_graph(llm, research, Usage(), submit_hub=submit)
            cfg = {"configurable": {"thread_id": f"t-{token_for}"}}
            await graph.ainvoke({"tender_id": TID, "spec": "R-01 test", "revisions": 0}, cfg)
            draft = graph.get_state(cfg).tasks[0].interrupts[0].value["buyer_draft"]  # what the person approves
            token = approval.issue_token(TID, draft) if token_for == "draft" else approval.issue_token(TID, "other")
            await graph.ainvoke(Command(resume={"approval_token": token}), cfg)
            return graph.get_state(cfg).values

    good, bad = asyncio.run(run("draft")), asyncio.run(run("other"))
    assert good["approved"] and good["submit_result"]["status"] == "accepted"
    assert bad["submit_result"]["status"] == "refused"  # a token for another draft is useless
    assert not bad["approved"]


@pytest.mark.parametrize("field,value", [("requirements", [None]), ("requirements", {}),
                                         ("required_sections", "Introduction"),
                                         ("requirements", [{"id": "R-01", "mandatory": "false"}])])
def test_reader_rejects_malformed_shapes(field, value):
    with pytest.raises(LLMError):
        validate_requirements({field: value})


def test_graph_budget_exhaustion_stops_before_calling_model():
    from tw.agents.baseline import TOKEN_BUDGET
    from tw.agents.multi import READER_TOOL, _forced

    usage = Usage()
    usage.input = TOKEN_BUDGET
    llm = ScriptedLLM(lambda *a: pytest.fail("exhausted budget called model"))
    with pytest.raises(LLMError, match="budget exhausted"):
        _forced(llm, usage, "reader", "system", "user", READER_TOOL)


def test_malformed_writer_output_becomes_a_run_error():
    llm, _ = scripted_model(load_gold(TID))
    original = llm.respond

    def respond(messages, tools):
        if [t["function"]["name"] for t in tools] == ["submit_draft"]:
            return _call("submit_draft", {"draft": {"unexpected": "object"}})
        return original(messages, tools)

    llm.respond = respond
    result = asyncio.run(run_multi(TID, llm))
    assert not result.finished and result.error == "writer: draft must contain text"


def test_reviewer_names_a_certification_promise_as_an_unsupported_promise():
    from tw.agents.multi import review

    promise = "Quorvelle Conseil s'engage à obtenir la certification ISO 14001 dans un délai de 18 mois."
    [issue] = review(f"# Mémoire technique\n\n{promise}\n", {"sections": [], "evidence": []})
    assert "ISO 14001" in issue and "promise" in issue.lower() and "no plan" in issue
    assert "does not hold" not in issue


def test_reviewer_sends_a_malformed_draft_back_with_the_occurrences():
    from tw.agents.multi import review

    state = {"sections": [], "evidence": []}
    [issue] = review("# Mémoire technique\n\nLe crit e8re de prix et la m\u00c3\u00a9thode sont d\u00e9crits.\n", state)
    assert "Malformed characters" in issue and "crit e8re" in issue and "m\u00c3\u00a9thode" in issue
    assert "rewrite" in issue.lower()
    assert review("# Mémoire technique\n\nLe critère de prix — 12 500 € « ferme » — est l’œuvre décrite.\n", state) == []


def test_malformed_characters_left_after_the_last_revision_are_open_issues():
    gold = load_gold(TID)
    llm, seen = scripted_model(gold)
    real = llm.respond

    def always_malformed(messages, tools):  # the writer never repairs the damaged word
        msg = real(messages, tools)
        call = (msg.get("tool_calls") or [{}])[0].get("function", {})
        if call.get("name") == "submit_draft":
            call["arguments"] = json.dumps({"draft": json.loads(call["arguments"])["draft"] + "\nLe crit e8re.\n"})
        return msg

    llm.respond = always_malformed
    res = asyncio.run(run_multi(TID, llm))
    assert res.revisions >= 1 and any("crit e8re" in i for i in res.open_issues)
    row = score(res, gold, 0)
    assert row["malformed"] and row["malformed_characters"][0]["text"] == "crit e8re" and row["fabrications"] == 0
