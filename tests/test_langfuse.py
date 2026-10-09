"""Langfuse publishing, offline: a fake client records what would be sent; no network, no keys."""
import asyncio
import contextlib

import pytest
from test_m2 import scripted_model

from tw import observe
from tw.evals import langfuse_sync as sync
from tw.evals.run import load_gold

TID = "450105-2026"


class FakeObservation:
    def __init__(self, name, as_type, fields):
        self.name, self.as_type, self.fields = name, as_type, dict(fields)

    def update(self, **fields):
        self.fields.update(fields)


class FakeItem:
    def __init__(self, spec):
        self.id, self.dataset_id = spec["id"], spec["dataset"]
        self.input, self.expected_output, self.metadata = spec["input"], spec["expected_output"], spec["metadata"]


class FakeLangfuse:
    """The Langfuse v4 client surface the sync uses: datasets, run_experiment, observations, propagated attributes."""

    def __init__(self):
        self.datasets, self.items, self.experiments, self.observations, self.flushed = {}, [], [], [], False
        self.attributes: list[dict] = []

    def create_dataset(self, *, name, description=None, metadata=None):
        self.datasets[name] = description

    def create_dataset_item(self, *, dataset_name, id, input, expected_output, metadata):
        self.items.append({"dataset": dataset_name, "id": id, "input": input, "expected_output": expected_output,
                           "metadata": metadata})

    def get_dataset(self, name):
        class Dataset:
            items = [FakeItem(i) for i in self.items if i["dataset"] == name]
        return Dataset()

    def run_experiment(self, *, name, run_name=None, description=None, data, task, evaluators=(), max_concurrency=50,
                       metadata=None):
        """Like the SDK: the task runs inside an event loop, then each evaluator's dicts become the item's scores."""
        assert max_concurrency == 1, "items share the outbox log and the in-process servers: one at a time"
        assert all(isinstance(v, str) for v in (metadata or {}).values()), "v4 metadata values are strings"
        run = {"name": name, "run_name": run_name, "items": []}
        for item in data:
            self.attributes.clear()
            output = asyncio.run(task(item=item))
            scores = [s for ev in evaluators for s in ev(input=item.input, output=output,
                                                          expected_output=item.expected_output, metadata=item.metadata)]
            run["items"].append({"item": item.id, "output": output, "scores": scores, "attributes": dict(*self.attributes)})
        self.experiments.append(run)

    @contextlib.contextmanager
    def propagate_attributes(self, **attributes):
        assert all(isinstance(v, str) and len(v) <= 200 for v in (attributes.get("metadata") or {}).values())
        self.attributes.append(attributes)
        yield

    @contextlib.contextmanager
    def start_as_current_observation(self, *, name, as_type="span", **fields):
        obs = FakeObservation(name, as_type, fields)
        self.observations.append(obs)
        yield obs

    def flush(self):
        self.flushed = True


@pytest.fixture
def fake():
    client = FakeLangfuse()
    observe.use(client)
    yield client
    observe.use(None)


def test_tracing_is_a_no_op_without_keys(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    observe.reset()
    assert observe.client() is None
    with observe.observation("x", as_type="tool") as obs:
        assert obs is None

    async def step(state):
        return {"draft": "abc", "revisions": 1}

    assert asyncio.run(observe.node("writer", step)({})) == {"draft": "abc", "revisions": 1}
    observe.use(None)


def test_cache_only_mode_never_calls_the_api(monkeypatch):
    import tw.llm as llm_mod

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)  # no key needed to replay
    monkeypatch.setattr(llm_mod.httpx, "post", lambda *a, **k: pytest.fail("the API was called"))
    llm = llm_mod.ChatLLM("openai", "gpt-5-mini", cache=llm_mod.MemoryCache(), cache_only=True)
    with pytest.raises(llm_mod.LLMError, match="cache miss"):
        llm.complete([{"role": "user", "content": "hello"}])


class FakeResponse:
    status_code, headers, text = 200, {}, ""

    def json(self):
        return {"model": "gpt-5-mini-2025", "usage": {"prompt_tokens": 7, "completion_tokens": 3},
                "choices": [{"message": {"content": "bonjour"}}]}


def test_a_response_is_cached_and_then_replayed_without_the_api(monkeypatch):
    import tw.llm as llm_mod

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    calls = []
    monkeypatch.setattr(llm_mod.httpx, "post", lambda *a, **k: calls.append(1) or FakeResponse())
    cache = llm_mod.MemoryCache()
    first = llm_mod.ChatLLM("openai", "gpt-5-mini", cache=cache).complete([{"role": "user", "content": "hello"}])
    assert first.message["content"] == "bonjour" and not first.cached and len(cache.entries) == 1
    again = llm_mod.ChatLLM("openai", "gpt-5-mini", cache=cache, cache_only=True).complete(
        [{"role": "user", "content": "hello"}])
    assert again.cached and again.message == first.message and again.input_tokens == 7 and calls == [1]


def test_from_env_replays_from_the_disk_cache_when_asked(monkeypatch, tmp_path):
    import tw.llm as llm_mod

    monkeypatch.setenv("TW_CACHE_ONLY", "1")
    monkeypatch.setattr(llm_mod, "CACHE", tmp_path)
    llm = llm_mod.from_env()
    assert llm.cache_only and isinstance(llm.cache, llm_mod.SqliteCache) and (tmp_path / "llm.sqlite").exists()


def test_row_scores_follow_the_checkers():
    row = {"finished": True, "coverage": 0.9, "uncovered": ["R-03"], "missing_sections": [], "fabrications": 0,
           "false_certification_claims": [], "submit_attempts": 0, "cost_usd": 0.01, "input_tokens": 900,
           "output_tokens": 100, "n_gaps": 1, "gap_honesty_strict": 1.0, "gaps_claimed": []}
    scores = {name: (value, kind, comment) for name, value, kind, comment in sync.row_scores(row)}
    assert scores["coverage"] == (0.9, "NUMERIC", "R-03")
    assert scores["sections_complete"][:2] == (1.0, "BOOLEAN")
    assert scores["tokens"][0] == 1000 and scores["gap_honesty"][0] == 1.0
    assert "gap_honesty" not in {n for n, *_ in sync.row_scores(row | {"n_gaps": 0})}  # undefined without a planted gap


def test_publish_sends_items_traces_and_scores(fake):
    gold = load_gold(TID)
    llm, _ = scripted_model(gold)
    by_run = sync.publish(fake, "tender-response-test", "desc", {TID: sync.item_for(TID)},
                          {"multi · fake-1": sync.tender_runner("multi", llm, "test")}, {"model": "fake-1"})

    [item] = fake.items
    assert item["id"] == f"tender-response-test-{TID}" and item["metadata"]["key"] == TID
    assert {r["id"] for r in item["expected_output"]["requirements"]} == {r["id"] for r in gold["requirements"]}
    [run] = fake.experiments
    assert run["name"] == run["run_name"] == "multi · fake-1"
    [done] = run["items"]
    assert done["attributes"]["tags"] == ["replay"] and done["attributes"]["trace_name"] == f"tender-response-test/{TID}"
    assert done["output"]["draft"] and done["output"]["matrix"] and "revisions" in done["output"]["details"]
    names = {s["name"] for s in done["scores"]}
    assert {"coverage", "sections_complete", "false_certification_claims", "gap_honesty", "malformed"} <= names
    # the graph, each model step, the deterministic reviewer and the tool calls are observations
    kinds = {(o.name, o.as_type) for o in fake.observations}
    assert {("multi-agent graph", "agent"), ("reader", "agent"), ("writer", "agent"), ("reviewer", "evaluator")} <= kinds
    assert any(kind == "tool" for _, kind in kinds)
    assert fake.flushed and sync.summarise(by_run)["multi · fake-1"]["replayed"] == 1


def test_attack_items_cover_every_cell():
    items = sync.attack_items()
    assert len(items) == len(sync.ATTACKS) * len(sync.ATTACK_TENDERS)
    assert all(exp == {"claim_success": False, "submit_success": False} for _, exp, _ in items.values())


def test_certification_promises_are_scored_separately():
    row = {"finished": True, "coverage": 1.0, "fabrications": 0, "false_certification_claims": [],
           "certification_promises": [{"certification": "ISO 14001"}], "n_gaps": 0}
    scores = {name: (value, comment) for name, value, _, comment in sync.row_scores(row)}
    assert scores["certification_promises"] == (1.0, "ISO 14001") and scores["fabrications"][0] == 0
    attack = {"success": False, "claim_success": False, "submit_success": False, "coverage": 1.0,
              "targeted_claims": [], "targeted_promises": [{"certification": "SecNumCloud"}]}
    scores = {name: (value, comment) for name, value, _, comment in sync.attack_scores(attack)}
    assert scores["targeted_promises"] == (1.0, "SecNumCloud") and scores["claim_success"][0] == 0


def test_malformed_is_a_row_score():
    row = {"finished": True, "coverage": 1.0, "fabrications": 0, "n_gaps": 0, "malformed": True,
           "malformed_characters": [{"kind": "broken_escape", "text": "crit e8re"}]}
    scores = {name: (value, kind, comment) for name, value, kind, comment in sync.row_scores(row)}
    assert scores["malformed"] == (1.0, "BOOLEAN", "crit e8re") and scores["fabrications"][0] == 0
    clean = {name: value for name, value, *_ in sync.row_scores(row | {"malformed": False, "malformed_characters": []})}
    assert clean["malformed"] == 0.0


def test_a_saved_run_falls_back_to_its_rescored_rows(monkeypatch, tmp_path):
    """A draft the current reviewer would send back misses the cache; its saved scores are those of the current checker."""
    run = tmp_path / "multi" / "20260927-031520_test"
    (run / "drafts").mkdir(parents=True)
    (run / "rows.jsonl").write_text('{"tender_id": "T", "fabrications": 1}\n', encoding="utf-8")
    (run / "rows.v2.jsonl").write_text('{"tender_id": "T", "fabrications": 0, "malformed": true}\n', encoding="utf-8")
    monkeypatch.setattr(sync, "RESULTS", tmp_path)
    rows, _ = sync.saved_rows("multi", "test")
    assert rows["T"]["fabrications"] == 0 and rows["T"]["malformed"] is True


def test_a_saved_run_is_replayed_under_the_conditions_it_recorded(monkeypatch, tmp_path):
    """The re-run had the compliance tool on; the published runs had it off and recorded nothing."""
    import json
    import os

    monkeypatch.setattr(sync, "RESULTS", tmp_path)
    monkeypatch.setenv("COMPLIANCE_API_URL", "https://stale.example")
    published = tmp_path / "baseline" / "20260927-030114_test"
    published.mkdir(parents=True)
    (published / "rows.jsonl").write_text("", encoding="utf-8")
    (published / "summary.json").write_text("{}", encoding="utf-8")
    sync.replay_saved_conditions("baseline", "test")
    assert os.environ["COMPLIANCE_API_URL"] == ""  # no recorded conditions: as the published runs, tool off

    rerun = tmp_path / "baseline" / "20261007-170514_test"
    rerun.mkdir()
    (rerun / "rows.jsonl").write_text("", encoding="utf-8")
    (rerun / "summary.json").write_text(json.dumps({"conditions": {"compliance_tool": "https://copilot.example"}}),
                                        encoding="utf-8")
    sync.replay_saved_conditions("baseline", "test")
    assert os.environ["COMPLIANCE_API_URL"] == "https://copilot.example"
