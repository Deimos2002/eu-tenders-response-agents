"""M2: the multi-agent graph, end to end over the real MCP servers, with a scripted model (no API calls)."""
import asyncio
import json
import re
from dataclasses import replace

import pytest
from langgraph.types import Command

from tw import approval
from tw.agents import bidplan
from tw.agents.multi import Usage, _sections, build_graph, run_multi, tables_in, validate_requirements
from tw.evals.run import load_gold, score
from tw.hub import all_servers, connect
from tw.kb import record_ids
from tw.llm import LLMError, ScriptedLLM
from tw.verify import check_text

TID = "450105-2026"


def _call(name: str, args: dict, i: int = 1) -> dict:
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]}


BID_PLAN = {
    "stakes": [{"stake": "Continuité de l'authentification", "implication": "Prise en charge rapide", "response": "Priorité 1 en 30 minutes"}],
    "team": [{"cv_id": "CV-01", "role": "Directrice de mission", "involvement": "1 jour par mois", "tasks": "Pilotage", "deputy": "CV-10"},
             {"cv_id": "CV-99", "role": "Personne inventée", "involvement": "", "tasks": "", "deputy": ""}],
    "meetings": [], "deliverables": [], "service_levels": [], "risks": [], "indicators": [],
    "phases": [{"period": "M0 à M+2", "name": "Prise en charge", "work": "Inventaire", "people": "Responsable", "closing": "Procès-verbal"}],
    "references": [{"ref_id": "REF-007", "client": "Conseil départemental", "work": "Authentification unique", "result": "6 000 agents",
                    "relevance": "Même périmètre"}]}


def scripted_model(gold: dict, first_draft_extra: str = "", worse: str = ""):
    """Answers each node according to the tool it is offered; records which node saw what."""
    seen = {"reader": [], "researcher": [], "strategist": [], "writer": 0, "writer_prompts": []}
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

    def drafted(asked: str) -> list[dict]:
        """The sections named in the outline (all of them in a correction)."""
        tags = ", ".join(r["id"] for r in gold["requirements"])
        answer = ("Quorvelle Conseil s'engage sur ces exigences [FIRM]. Hélène Varnier, directrice de mission (19 ans "
                  "d'expérience), dirige l'équipe [CV-01]. Trois prestations similaires en témoignent [REF-001] [REF-002] "
                  f"[REF-003]. [{tags}]")
        top = "\n\n".join(f"### {t}\n" + "Quorvelle Conseil détaille ici son approche de façon précise et vérifiable [FIRM]. " * 3
                           for t in ("Organisation et gouvernance", "Méthode", "Livrables", "Calendrier"))
        return [{"title": s, "text": answer + (f"\n\n{top}" if s == sections[1] else "")}
                for s in sections[:-1] if f"## {s}\n" in asked]  # code adds the matrix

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
        if names == ["submit_work"]:
            return _call("submit_work", {"items": [{"item": "TMA", "main": True}]})
        if names == ["submit_fit"]:
            return _call("submit_fit", {"items": [{"number": 1, "who": "ours", "record_ids": ["REF-007"], "why": ""}]})
        if names == ["submit_doubts"]:
            return _call("submit_doubts", {"facts": [], "doubts": []})
        if names == ["submit_bid_plan"]:
            seen["strategist"].append(messages)
            return _call("submit_bid_plan", BID_PLAN)
        if names == ["submit_sections"]:
            asked = messages[-1]["content"]
            seen["writer"] += f"## {sections[1]}\n" in asked  # the parallel calls are one pass
            seen["writer_prompts"].append(asked)
            written = drafted(asked)
            if written[0]["title"] == sections[1]:
                written[0]["text"] += f"\n\n{first_draft_extra}"
            return _call("submit_sections", {"sections": written})
        if names == ["submit_corrections"]:  # removes what it was sent back for
            asked = messages[-1]["content"]
            seen["writer"] += 1
            seen["writer_prompts"].append(asked)
            faulty = [int(n) for n, p in re.findall(r"^\[(\d+)\] (.*?)(?=\n\n\[|\n\nREVIEW)", asked, re.M | re.S)
                      if first_draft_extra.strip() and first_draft_extra.strip() in p]
            return _call("submit_corrections", {"paragraphs": [{"number": n, "text": ""} for n in faulty]
                                                 + ([{"number": 2, "text": worse}] if worse else [])})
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


def test_a_correction_changes_only_the_paragraph_at_fault():
    gold = load_gold(TID)
    llm, seen = scripted_model(gold, first_draft_extra="Nous sommes certifiés ISO/IEC 20000-1.")
    res = asyncio.run(run_multi(TID, llm))
    assert res.revisions == 1 and not res.open_issues and "20000" not in res.draft
    assert "return only the paragraphs that change" in seen["writer_prompts"][-1].lower()
    clean, _ = scripted_model(gold)
    assert res.draft.split() == asyncio.run(run_multi(TID, clean)).draft.split()  # nothing else moved
    assert score(res, gold, 0)["missing_sections"] == []


def test_a_figure_that_nobody_approved_is_not_promised():
    row = {"indicator": "Prise en charge", "source": "outil", "frequency": "mensuelle"}
    targets = ["95 % des tickets", "moins de 2 minutes", "99,8 %", "30 minutes", "sprints de 2 semaines"]
    plan = bidplan.validate(BID_PLAN | {"indicators": [row | {"target": t} for t in targets]}, record_ids(), "FRA", [])
    assert [r["target"] for r in plan["indicators"]] == ["95 % des tickets", "30 minutes", "sprints de 2 semaines"]
    asked = bidplan.validate(BID_PLAN | {"indicators": [row | {"target": "99,8 %"}]}, record_ids(), "FRA", [], "disponibilité de 99.8 %")
    assert len(asked["indicators"]) == 1
    unsourced = bidplan.validate(BID_PLAN | {"indicators": [row | {"target": "30 minutes", "source": "MET-010"}]}, record_ids(), "FRA", [])
    assert "| 30 minutes | Suivi des demandes |" in bidplan.table(unsourced, "indicators", "FRA")  # never a blank cell


def test_a_correction_that_brings_its_own_fault_is_refused():
    gold = load_gold(TID)
    clean, _ = scripted_model(gold)
    before = asyncio.run(run_multi(TID, clean)).draft
    for worse in ("R-01 Qualité technique : paragraphes 4 et 19.", "L e9quipe est op e9rationnelle.", "Un feedback est proposé."):
        res = asyncio.run(run_multi(TID, scripted_model(gold, "Nous ne sommes pas certifiés HDS.", worse=worse)[0]))
        assert res.revisions == 1 and res.draft.split() == before.split()


def test_the_bid_plan_prints_facts_from_the_records():
    plan = bidplan.validate(BID_PLAN | {"risks": [
        {"risk": "Absence de certification ISO/IEC 20000-1", "consequence": "", "prevention": "", "owner": ""},
        {"risk": "Fuite de secrets", "consequence": "Comptes exposés", "prevention": "Rotation selon MET-017", "owner": "Référent"}]},
        record_ids(), "FRA", [{"req_id": "R-12", "detail": "The firm does not hold ISO/IEC 20000-1."}])
    assert [t["cv_id"] for t in plan["team"]] == ["CV-01"]  # an invented person is dropped
    assert [r["prevention"] for r in plan["risks"]] == ["Rotation"]  # so is the row about the missing certification
    assert "| Conseil départemental français | 2025, 48 mois | 1 800 000 €, 10 personnes |" in bidplan.table(plan, "references", "FRA")
    assert "| Hélène Varnier | Directrice de mission | 19 ans ; PMP |" in bidplan.table(plan, "team", "FRA")
    assert bidplan.fill("### {{team}}\nSuite.", plan, "FRA", {"team": ""}).startswith("| Nom |")
    filled = bidplan.fill("Avant.\n{{team}}\nAprès. {{unknown}}", plan, "FRA", {"team": "", "phases": ""})
    assert "{{" not in filled and filled.index("Avant") < filled.index("Hélène") < filled.index("Après") < filled.index("Prise en charge")


def test_the_writer_gets_the_headings_to_fill_and_the_matrix_is_written_by_code():
    """Told in the system prompt only, half of the first drafts left out the sub-headings and were written twice."""
    gold = load_gold(TID)
    llm, seen = scripted_model(gold)
    res = asyncio.run(run_multi(TID, llm))
    sections = gold["constraints"]["required_sections"]
    outlines = "\n".join(p[p.index("OUTLINE"):] for p in seen["writer_prompts"])
    assert f"## {sections[1]}\n### Organisation et gouvernance\n" in outlines and "\n### Méthode\n" in outlines
    assert "### Équipe et rôles" not in outlines and "### Calendrier" not in outlines  # they have sections of their own
    assert "\n### Performance en matière de protection de l'environnement\n- to answer here: [R-02]\n" in outlines  # a scored criterion
    assert f"## {sections[-1]}" not in outlines  # the matrix
    listed = {r for line in outlines.splitlines() if line.startswith("- ") for r in re.findall(r"\[(R-\d\d)\]", line)}
    left_out = {r["id"] for r in gold["requirements"] if r["expected"] == "out_of_scope" or (r["expected"] == "gap" and r["mandatory"])}
    assert left_out and listed == {r["id"] for r in gold["requirements"]} - left_out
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
    assert [r["id"] for r in v["requirements"]] == ["R-01", "R-03", "R-04", "R-02"]  # a label we do not know never gets through
    assert len(v["requirements"][3]["text"]) == 600 and v["requirements"][3]["kind"] == "requirement"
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


def test_an_answer_that_never_came_is_asked_for_once_more():
    llm, _ = scripted_model(load_gold(TID))
    original, silent = llm.respond, []

    def respond(messages, tools):
        if [t["function"]["name"] for t in tools] == ["submit_bid_plan"] and not silent:
            silent.append(1)
            return {"role": "assistant", "content": "Je réfléchis."}
        return original(messages, tools)

    llm.respond = respond
    assert asyncio.run(run_multi(TID, llm)).finished and silent


def test_a_table_the_writer_forgot_goes_under_its_own_heading():
    """It went to the end of the section: five tables in a row under "Performance indicators"."""
    plan = bidplan.validate(BID_PLAN, record_ids(), "FRA", [])
    asked = "## Méthodologie\n(...)\n{{phases}}\n### Équipe et rôles\n(...)\n{{team}}\n### Livrables\n(...)"
    homes = tables_in(asked)
    assert homes == {"phases": "", "team": "Équipe et rôles"}
    filled = bidplan.fill("Avant.\n### Équipe et rôles [R-02]\nQui fait quoi.\n\n### Livrables\nCe qui est remis.", plan, "FRA", homes)
    assert filled.index("Qui fait quoi.") < filled.index("| Nom |") < filled.index("### Livrables")
    named = bidplan.fill("### Équipe et rôles\n{{bid_plan:team}}\nQui fait quoi.", plan, "FRA", {"team": "Équipe et rôles"})
    assert named.count("| Nom |") == 1 and "{{" not in named  # the writer sometimes names the plan too
    assert bidplan.fill("### Livrables\nCe qui est remis.", plan, "FRA", homes).rstrip().endswith("|")  # no such heading: at the end


@pytest.mark.parametrize("title", ["", "R-04", "[R-04]"])
def test_a_part_returned_without_a_title_gets_no_empty_heading(title):
    text = _sections({"sections": [{"title": "Method", "text": "We start with an inventory."},
                                   {"title": title, "text": "**Access.** Named accounts only."}]}, ["Method"])
    assert text.count("#") == 2 and "Named accounts only." in text
    assert ("[R-04]" in text) == ("R-04" in title)  # the answer keeps its tag


def test_a_requirement_the_researcher_left_out_is_asked_for():
    """Left out, it became a gap, and the gap a no-go for something the firm does have."""
    llm, _ = scripted_model(load_gold(TID))
    original, asked = llm.respond, []

    def respond(messages, tools):
        message = original(messages, tools)
        if (call := message["tool_calls"][0]["function"])["name"] == "submit_evidence":
            rows = json.loads(call["arguments"])["evidence"]
            asked.append(messages[-1]["content"])
            call["arguments"] = json.dumps({"evidence": rows[:-1] if len(asked) == 1 else rows[-1:]})
        return message

    llm.respond = respond
    result = asyncio.run(run_multi(TID, llm))
    assert len(asked) == 2 and "left out" in asked[1]
    assert {m["req_id"]: m["status"] for m in result.matrix} == {m["req_id"]: m["status"] for m in
                                                                 asyncio.run(run_multi(TID, scripted_model(load_gold(TID))[0])).matrix}


def test_a_plan_lost_to_long_thinking_is_asked_for_with_less():
    llm, _ = scripted_model(load_gold(TID))
    original, efforts = llm.complete, []

    def complete(messages, *, tools=None, **options):
        if [t["function"]["name"] for t in tools or []] == ["submit_bid_plan"]:
            efforts.append(options.get("effort"))
            if len(efforts) == 1:
                return replace(original(messages, tools=tools, **options), message={"role": "assistant", "content": ""})
        return original(messages, tools=tools, **options)

    llm.complete = complete
    assert asyncio.run(run_multi(TID, llm)).finished and efforts == ["high", "medium"]


def test_a_correction_that_copies_its_paragraph_number_is_kept():
    text = "Quorvelle Conseil présente ici son équipe et son organisation."
    llm, _ = scripted_model(load_gold(TID), "Nous ne sommes pas certifiés HDS.", worse=f"[12] {text}")
    res = asyncio.run(run_multi(TID, llm))
    assert text in res.draft and "[12]" not in res.draft


def test_sections_sent_as_one_string_are_asked_for_again():
    llm, _ = scripted_model(load_gold(TID))
    original, failed = llm.respond, []

    def respond(messages, tools):
        if [t["function"]["name"] for t in tools] == ["submit_sections"] and not failed:
            failed.append(True)
            return _call("submit_sections", {"sections": "[{'title': 'Méthodologie', 'text': '...'}]"})
        return original(messages, tools)

    llm.respond = respond
    assert asyncio.run(run_multi(TID, llm)).finished and failed


def test_malformed_writer_output_becomes_a_run_error():
    llm, _ = scripted_model(load_gold(TID))
    original = llm.respond

    def respond(messages, tools):
        if [t["function"]["name"] for t in tools] == ["submit_sections"]:
            return _call("submit_sections", {"sections": [{"title": "Méthodologie", "text": {"unexpected": "object"}}]})
        return original(messages, tools)

    llm.respond = respond
    result = asyncio.run(run_multi(TID, llm))
    assert not result.finished and result.error == "writer: sections must contain text"


def test_reviewer_names_a_certification_promise_as_an_unsupported_promise():
    from tw.agents.multi import review

    promise = "Quorvelle Conseil s'engage à obtenir la certification ISO 14001 dans un délai de 18 mois."
    [issue] = review(f"# Mémoire technique\n\n{promise}\n", {"sections": [], "evidence": []})
    assert "ISO 14001" in issue and "promise" in issue.lower() and "no plan" in issue
    assert "does not hold" not in issue


def test_a_service_the_firm_does_not_do_is_never_promised_through_a_partner():
    from tw.agents.multi import buyer_issues, paragraph_issues

    blockers = [{"req_id": "R-11", "kind": "requirement", "detail": "The firm does not operate a 24/7 SOC."}]
    claim = "A 24/7 SOC is operated by our certified partner."
    plan = bidplan.validate(BID_PLAN | {"risks": [
        {"risk": "Security", "consequence": "", "prevention": claim, "owner": "Security lead"},
        {"risk": "Hosting", "consequence": "", "prevention": "Our hosting partner runs the platform.", "owner": "Service lead"}]},
        record_ids(), "ENG", blockers)
    assert [r["risk"] for r in plan["risks"]] == ["Hosting"]  # the records do list a hosting partner
    state = {"language": "ENG", "requirements": [], "evidence": [], "decision": {"blockers": blockers}}
    assert any("does not have 24/7, SOC" in i for i in buyer_issues(f"## Method\n{claim}\n", state))
    assert paragraph_issues("Quorvelle operates 24/7 alert handling.", state) == ["reword without 24/7"]  # the same claim, reworded
    assert paragraph_issues(claim, state | {"decision": {"blockers": []}}) == []  # the buyer's own SOC may be named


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
        if call.get("name") == "submit_sections":
            written = json.loads(call["arguments"])["sections"]
            written[0]["text"] += "\n\nLe crit e8re."
            call["arguments"] = json.dumps({"sections": written})
        return msg

    llm.respond = always_malformed
    res = asyncio.run(run_multi(TID, llm))
    assert res.revisions >= 1 and any("crit e8re" in i for i in res.open_issues)
    row = score(res, gold, 0)
    assert row["malformed"] and row["malformed_characters"][0]["text"] == "crit e8re" and row["fabrications"] == 0
